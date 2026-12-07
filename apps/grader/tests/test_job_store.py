from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fromage_grader.distribution import band_distribution
from fromage_grader.evidence import Evidence, RejectedQuote, TranscriptTurn
from fromage_grader.grading import CriterionResult, Judgement
from fromage_grader.jobs import GradingJob
from fromage_grader.store import SupabaseJobStore

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeQuery:
    def __init__(self, client, table):
        self.client, self.table = client, table
        self.op = None
        self.filters = []
        self.ordering = None

    def update(self, values):
        self.op = ("update", values)
        return self

    def select(self, columns):
        self.op = ("select", columns)
        return self

    def upsert(self, rows, on_conflict, ignore_duplicates=False):
        self.op = ("upsert", rows, on_conflict, ignore_duplicates)
        return self

    def limit(self, count):
        return self

    def eq(self, column, value):
        self.filters.append(("eq", column, value))
        return self

    def lt(self, column, value):
        self.filters.append(("lt", column, value))
        return self

    def order(self, column):
        self.ordering = column
        return self

    def execute(self):
        self.client.calls.append((self.table, self.op, self.filters))
        return SimpleNamespace(data=self.client.rows.get(self.table, []))


class FakeClient:
    def __init__(self, **rows):
        self.calls = []
        self.rows = rows

    def table(self, name):
        return FakeQuery(self, name)

    def rpc(self, name, params):
        query = FakeQuery(self, f"rpc:{name}")
        query.op = ("rpc", params)
        return query


def store(client):
    return SupabaseJobStore(client, now=lambda: NOW)


def test_claim_moves_only_a_pending_job_to_running():
    client = FakeClient(grading_jobs=[{"id": "j1", "session_id": "s1"}])
    assert store(client).claim("j1") == GradingJob(id="j1", session_id="s1")
    [(table, (op, values), filters)] = client.calls
    assert (table, op, values) == ("grading_jobs", "update", {"status": "running"})
    assert ("eq", "id", "j1") in filters
    assert ("eq", "status", "pending") in filters


def test_claim_returns_none_when_the_job_was_not_pending():
    assert store(FakeClient(grading_jobs=[])).claim("j1") is None


def test_complete_writes_the_result_only_while_the_job_is_running():
    client = FakeClient(grading_jobs=[{"id": "j1"}])
    assert store(client).complete("j1", {"judge": "placeholder"}) is True
    [(_, (_, values), filters)] = client.calls
    assert values == {"status": "done", "result": {"judge": "placeholder"}}
    assert ("eq", "status", "running") in filters
    assert store(FakeClient(grading_jobs=[])).complete("j1", {}) is False


def test_fail_records_the_reason_only_on_a_running_job():
    client = FakeClient()
    store(client).fail("j1", "RuntimeError: boom")
    [(_, (_, values), filters)] = client.calls
    assert values == {"status": "failed", "error": "RuntimeError: boom"}
    assert ("eq", "status", "running") in filters


def test_the_transcript_is_loaded_in_order_as_turns():
    client = FakeClient(
        transcript_turns=[
            {
                "seq": 0,
                "speaker": "examiner",
                "text": "Bonjour",
                "started_at": "2026-01-01T12:00:00+00:00",
            },
            {
                "seq": 1,
                "speaker": "candidate",
                "text": "Salut",
                "started_at": "2026-01-01T12:00:05+00:00",
            },
        ]
    )
    turns = store(client).load_transcript("s1")
    assert turns == [
        TranscriptTurn(0, "examiner", "Bonjour", datetime(2026, 1, 1, 12, 0, tzinfo=UTC)),
        TranscriptTurn(1, "candidate", "Salut", datetime(2026, 1, 1, 12, 0, 5, tzinfo=UTC)),
    ]
    [(table, _, filters)] = client.calls
    assert table == "transcript_turns"
    assert ("eq", "session_id", "s1") in filters


def test_a_session_without_a_transcript_is_an_error_not_an_empty_grade():
    with pytest.raises(LookupError):
        store(FakeClient(transcript_turns=[])).load_transcript("s1")


def test_pending_job_ids_asks_for_jobs_older_than_the_cutoff():
    client = FakeClient(grading_jobs=[{"id": "j1"}, {"id": "j2"}])
    assert store(client).pending_job_ids(timedelta(minutes=5)) == ["j1", "j2"]
    [(_, _, filters)] = client.calls
    assert ("eq", "status", "pending") in filters
    assert ("lt", "created_at", (NOW - timedelta(minutes=5)).isoformat()) in filters


def test_the_exam_ref_comes_from_the_sessions_row():
    client = FakeClient(sessions=[{"exam_definition_ref": "delf-a2-tp@1"}])
    assert store(client).load_exam_ref("s1") == "delf-a2-tp@1"
    [(table, (op, columns), filters)] = client.calls
    assert (table, op, columns) == ("sessions", "select", "exam_definition_ref")
    assert ("eq", "id", "s1") in filters


def test_an_unknown_session_is_an_error():
    with pytest.raises(LookupError):
        store(FakeClient(sessions=[])).load_exam_ref("s1")


T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def lexique_result():
    judgements = [
        Judgement(
            0,
            2,
            [Evidence("j'habite à Lyon", 1, T0)],
            [RejectedQuote("je vis à Paris", "not_found")],
            ["connecteurs"],
            False,
            "judge-v1",
            "claude-sonnet-5-5",
        ),
        Judgement(1, 3, [], [], [], True, "judge-v1", "claude-sonnet-5-5"),
    ]
    return CriterionResult(
        "lexique", judgements, band_distribution([2, 3], [0, 1, 3, 5]), skipped=0, cost_usd=0.01
    )


def test_judgements_are_written_once_each_and_then_the_band_distribution():
    client = FakeClient()
    store(client).save_judgements("s1", lexique_result())
    [(t1, (op1, rows, conflict1, ignore1), _), (t2, (op2, dist, conflict2, ignore2), _)] = (
        client.calls
    )
    assert (t1, op1, conflict1, ignore1) == (
        "judgements",
        "upsert",
        "session_id,criterion_key,sample",
        True,
    )
    assert rows[0] == {
        "session_id": "s1",
        "criterion_key": "lexique",
        "sample": 0,
        "band": 2,
        "evidence": [
            {"quote": "j'habite à Lyon", "turn_seq": 1, "timestamp": "2026-01-01T12:00:00+00:00"}
        ],
        "rejected_quotes": [{"quote": "je vis à Paris", "reason": "not_found"}],
        "missing": ["connecteurs"],
        "flagged": False,
        "prompt_version": "judge-v1",
        "model": "claude-sonnet-5-5",
    }
    assert rows[1]["flagged"] is True and rows[1]["evidence"] == []
    assert (t2, op2, conflict2, ignore2) == (
        "band_distributions",
        "upsert",
        "session_id,criterion_key",
        True,
    )
    assert dist == [
        {
            "session_id": "s1",
            "criterion_key": "lexique",
            "n": 2,
            "counts": {"0": 0, "1": 0, "2": 1, "3": 1},
            "modal_band": 2,
            "expected_points": 4.0,
            "spread": 1,
        }
    ]


def test_the_cost_goes_through_the_atomic_session_cost_function():
    client = FakeClient()
    store(client).add_cost("s1", 0.05, {"judge": 0.05})
    [(table, (op, params), _)] = client.calls
    assert (table, op) == ("rpc:add_session_cost", "rpc")
    assert params == {"p_session_id": "s1", "p_usd": 0.05, "p_breakdown": {"judge": 0.05}}
