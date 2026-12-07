from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fromage_grader.distribution import band_distribution
from fromage_grader.evidence import TranscriptTurn
from fromage_grader.grading import CriterionResult, GradeOutcome, Judgement
from fromage_grader.jobs import (
    GradingJob,
    job_result,
    respawn_pending,
    run_job,
)
from fromage_grader.judge import JudgeError

T0 = datetime(2026, 1, 1, tzinfo=UTC)
TRANSCRIPT = [
    TranscriptTurn(0, "examiner", "Bonjour, présentez-vous.", T0),
    TranscriptTurn(1, "candidate", "Je m'appelle Léa.", T0),
    TranscriptTurn(2, "candidate", "J'habite à Lyon.", T0),
]


def criterion_result(cost=0.02):
    judgements = [
        Judgement(i, 2, [], [], [], True, "judge-v1", "claude-sonnet-5-5") for i in range(3)
    ]
    return CriterionResult(
        "lexique", judgements, band_distribution([2, 2, 2], [0, 1, 3, 5]), skipped=0, cost_usd=cost
    )


class FakeGrader:
    def __init__(self, outcome=None, error=None):
        self.outcome = outcome or GradeOutcome([criterion_result()], 0.02)
        self.error = error
        self.calls = []

    def grade(self, exam_ref, transcript):
        self.calls.append((exam_ref, transcript))
        if self.error:
            raise self.error
        return self.outcome


class FakeStore:
    """Mimics the grading_jobs table: a job can only be claimed while it is pending."""

    def __init__(self, status="pending", transcript=None):
        self.job = GradingJob(id="j1", session_id="s1")
        self.exam_ref = "delf-a2-tp@1"
        self.saved = []
        self.costs = []
        self.cost_error = None
        self.status = status
        self.transcript = TRANSCRIPT if transcript is None else transcript
        self.result = None
        self.error = None
        self.results_written = 0
        self.transcript_loads = 0
        self.load_error = None
        self.pending = []
        self.pending_asked = None

    def claim(self, job_id):
        if job_id != self.job.id or self.status != "pending":
            return None
        self.status = "running"
        return self.job

    def load_transcript(self, session_id):
        self.transcript_loads += 1
        if self.load_error:
            raise self.load_error
        return self.transcript

    def load_exam_ref(self, session_id):
        return self.exam_ref

    def save_judgements(self, session_id, result):
        self.saved.append((session_id, result))

    def add_cost(self, session_id, usd, breakdown):
        if self.cost_error:
            raise self.cost_error
        self.costs.append((session_id, usd, breakdown))

    def complete(self, job_id, result):
        if self.status != "running":
            return False
        self.status, self.result = "done", result
        self.results_written += 1
        return True

    def fail(self, job_id, error):
        if self.status == "running":
            self.status, self.error = "failed", error

    def pending_job_ids(self, older_than):
        self.pending_asked = older_than
        return self.pending


class FakeSpan:
    def __init__(self):
        self.updates = []

    def update(self, **fields):
        self.updates.append(fields)


class FakeTrace:
    def __init__(self):
        self.spans = []
        self.jobs = []

    @contextmanager
    def __call__(self, job):
        span = FakeSpan()
        self.spans.append(span)
        self.jobs.append(job)
        yield span


def test_a_pending_job_is_judged_and_done_with_a_summary_of_the_judgements():
    store, grader = FakeStore(), FakeGrader()
    assert run_job("j1", store, FakeTrace(), grader) == "done"
    assert store.status == "done"
    assert grader.calls == [("delf-a2-tp@1", TRANSCRIPT)]
    assert store.result == job_result(grader.outcome)


def test_the_judgements_are_saved_and_the_cost_is_added_to_the_session():
    store, grader = FakeStore(), FakeGrader()
    run_job("j1", store, FakeTrace(), grader)
    assert store.saved == [("s1", grader.outcome.criteria[0])]
    assert store.costs == [("s1", 0.02, {"judge": 0.02})]


def test_running_a_job_twice_judges_and_charges_once():
    store, grader = FakeStore(), FakeGrader()
    trace = FakeTrace()
    assert run_job("j1", store, trace, grader) == "done"
    first = store.result
    assert run_job("j1", store, trace, grader) == "skipped"
    assert store.results_written == 1
    assert store.result == first
    assert store.transcript_loads == 1
    assert len(grader.calls) == 1
    assert len(store.saved) == 1
    assert len(store.costs) == 1
    assert len(trace.spans) == 1


@pytest.mark.parametrize("status", ["running", "done", "failed"])
def test_a_job_that_is_not_pending_is_left_alone(status):
    store, grader = FakeStore(status=status), FakeGrader()
    assert run_job("j1", store, FakeTrace(), grader) == "skipped"
    assert store.status == status
    assert store.transcript_loads == 0
    assert store.results_written == 0
    assert grader.calls == []


def test_an_unknown_job_is_skipped():
    store, grader = FakeStore(), FakeGrader()
    assert run_job("nope", store, FakeTrace(), grader) == "skipped"
    assert store.status == "pending"


def test_a_failure_marks_the_job_failed_and_keeps_the_reason():
    store, grader = FakeStore(), FakeGrader()
    store.load_error = RuntimeError("database down")
    assert run_job("j1", store, FakeTrace(), grader) == "failed"
    assert store.status == "failed"
    assert store.error == "RuntimeError: database down"
    assert store.results_written == 0
    assert grader.calls == []


def test_a_judge_failure_fails_the_job_and_still_charges_what_was_spent():
    store = FakeStore()
    grader = FakeGrader(error=JudgeError("RuntimeError: overloaded", 0.013))
    assert run_job("j1", store, FakeTrace(), grader) == "failed"
    assert store.status == "failed"
    assert store.error == "JudgeError: RuntimeError: overloaded"
    assert store.saved == []
    assert store.costs == [("s1", 0.013, {"judge": 0.013})]


def test_a_failure_that_cost_nothing_adds_no_cost():
    store = FakeStore()
    run_job("j1", store, FakeTrace(), FakeGrader(error=ValueError("bad")))
    assert store.costs == []


def test_a_cost_that_cannot_be_recorded_does_not_hide_the_real_failure():
    store = FakeStore()
    store.cost_error = RuntimeError("rpc down")
    grader = FakeGrader(error=JudgeError("boom", 0.5))
    assert run_job("j1", store, FakeTrace(), grader) == "failed"
    assert store.error == "JudgeError: boom"


def test_a_failed_job_is_not_run_again():
    store, grader = FakeStore(), FakeGrader()
    store.load_error = RuntimeError("boom")
    run_job("j1", store, FakeTrace(), grader)
    store.load_error = None
    assert run_job("j1", store, FakeTrace(), grader) == "skipped"
    assert store.status == "failed"


def test_each_run_is_traced_with_its_outcome():
    store, grader = FakeStore(), FakeGrader()
    trace = FakeTrace()
    run_job("j1", store, trace, grader)
    assert trace.jobs == [GradingJob(id="j1", session_id="s1")]
    assert trace.spans[0].updates[-1] == {"output": {"outcome": "done"}}


def test_a_failed_run_is_traced_as_an_error():
    store, grader = FakeStore(), FakeGrader()
    store.load_error = ValueError("bad transcript")
    trace = FakeTrace()
    run_job("j1", store, trace, grader)
    [update] = trace.spans[0].updates
    assert update["level"] == "ERROR"
    assert update["status_message"] == "ValueError: bad transcript"
    assert update["output"] == {"outcome": "failed"}


def test_the_job_result_summarises_each_criterion_without_the_evidence():
    result = job_result(GradeOutcome([criterion_result()], 0.02))
    assert result == {
        "judge": "judge-v1",
        "cost_usd": 0.02,
        "criteria": {
            "lexique": {
                "modal_band": 2,
                "expected_points": 3.0,
                "n": 3,
                "spread": 0,
                "flagged": 3,
                "skipped": 0,
            }
        },
    }


def test_the_cron_respawns_every_stuck_pending_job():
    store = FakeStore()
    store.pending = ["j1", "j2"]
    spawned = []
    assert respawn_pending(store, spawned.append) == ["j1", "j2"]
    assert spawned == ["j1", "j2"]


def test_the_cron_only_asks_for_jobs_old_enough_for_the_webhook_to_have_missed():
    store = FakeStore()
    respawn_pending(store, lambda job_id: None, older_than=timedelta(minutes=3))
    assert store.pending_asked == timedelta(minutes=3)
    respawn_pending(store, lambda job_id: None)
    assert store.pending_asked >= timedelta(minutes=1)


def test_the_cron_does_nothing_when_no_job_is_stuck():
    spawned = []
    assert respawn_pending(FakeStore(), spawned.append) == []
    assert spawned == []
