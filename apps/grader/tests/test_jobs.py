from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fromage_grader.evidence import TranscriptTurn
from fromage_grader.jobs import (
    GradingJob,
    placeholder_result,
    respawn_pending,
    run_job,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
TRANSCRIPT = [
    TranscriptTurn(0, "examiner", "Bonjour, présentez-vous.", T0),
    TranscriptTurn(1, "candidate", "Je m'appelle Léa.", T0),
    TranscriptTurn(2, "candidate", "J'habite à Lyon.", T0),
]


class FakeStore:
    """Mimics the grading_jobs table: a job can only be claimed while it is pending."""

    def __init__(self, status="pending", transcript=None):
        self.job = GradingJob(id="j1", session_id="s1")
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


def test_a_pending_job_runs_to_done_with_a_placeholder_result():
    store = FakeStore()
    assert run_job("j1", store, FakeTrace()) == "done"
    assert store.status == "done"
    assert store.result == placeholder_result(TRANSCRIPT)


def test_running_a_job_twice_writes_one_result():
    store = FakeStore()
    trace = FakeTrace()
    assert run_job("j1", store, trace) == "done"
    first = store.result
    assert run_job("j1", store, trace) == "skipped"
    assert store.results_written == 1
    assert store.result == first
    assert store.transcript_loads == 1
    assert len(trace.spans) == 1


@pytest.mark.parametrize("status", ["running", "done", "failed"])
def test_a_job_that_is_not_pending_is_left_alone(status):
    store = FakeStore(status=status)
    assert run_job("j1", store, FakeTrace()) == "skipped"
    assert store.status == status
    assert store.transcript_loads == 0
    assert store.results_written == 0


def test_an_unknown_job_is_skipped():
    store = FakeStore()
    assert run_job("nope", store, FakeTrace()) == "skipped"
    assert store.status == "pending"


def test_a_failure_marks_the_job_failed_and_keeps_the_reason():
    store = FakeStore()
    store.load_error = RuntimeError("database down")
    assert run_job("j1", store, FakeTrace()) == "failed"
    assert store.status == "failed"
    assert store.error == "RuntimeError: database down"
    assert store.results_written == 0


def test_a_failed_job_is_not_run_again():
    store = FakeStore()
    store.load_error = RuntimeError("boom")
    run_job("j1", store, FakeTrace())
    store.load_error = None
    assert run_job("j1", store, FakeTrace()) == "skipped"
    assert store.status == "failed"


def test_each_run_is_traced_with_its_outcome():
    store = FakeStore()
    trace = FakeTrace()
    run_job("j1", store, trace)
    assert trace.jobs == [GradingJob(id="j1", session_id="s1")]
    assert trace.spans[0].updates[-1] == {"output": {"outcome": "done"}}


def test_a_failed_run_is_traced_as_an_error():
    store = FakeStore()
    store.load_error = ValueError("bad transcript")
    trace = FakeTrace()
    run_job("j1", store, trace)
    [update] = trace.spans[0].updates
    assert update["level"] == "ERROR"
    assert update["status_message"] == "ValueError: bad transcript"
    assert update["output"] == {"outcome": "failed"}


def test_the_placeholder_result_says_it_is_a_placeholder_and_counts_turns():
    assert placeholder_result(TRANSCRIPT) == {
        "judge": "placeholder",
        "turns": 3,
        "candidate_turns": 2,
    }
    assert placeholder_result([]) == {"judge": "placeholder", "turns": 0, "candidate_turns": 0}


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
