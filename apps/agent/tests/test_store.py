from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fromage_agent.store import SupabaseStore

T0 = datetime(2026, 1, 1, tzinfo=UTC)


class FakeQuery:
    def __init__(self, client, table):
        self.client, self.table = client, table
        self.op = None
        self.filters = []

    def insert(self, rows):
        self.op = ("insert", rows)
        return self

    def upsert(self, rows, on_conflict=None, ignore_duplicates=False):
        self.op = ("upsert", rows, on_conflict, ignore_duplicates)
        return self

    def update(self, values):
        self.op = ("update", values)
        return self

    def select(self, columns):
        self.op = ("select", columns)
        return self

    def limit(self, count):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    async def execute(self):
        self.client.calls.append((self.table, self.op, self.filters))
        if self.op[0] == "select":
            return SimpleNamespace(data=self.client.select_rows)
        return SimpleNamespace(data=self.client.update_rows if self.op[0] == "update" else [])


class FakeClient:
    def __init__(self):
        self.calls = []
        self.update_rows = [{"id": "d1"}]
        self.select_rows = []

    def table(self, name):
        return FakeQuery(self, name)


async def test_add_turn_defaults_keep_echo_turns_valid():
    client = FakeClient()
    await SupabaseStore(client).add_turn("s1", 0, "examiner", "Bonjour", T0, None)
    [(table, (op, row), _)] = client.calls
    assert (table, op) == ("transcript_turns", "insert")
    assert row["part_key"] is None
    assert row["kind"] == "reply"


async def test_add_turn_records_part_and_kind():
    client = FakeClient()
    await SupabaseStore(client).add_turn(
        "s1", 3, "examiner", "Pouvez-vous répéter ?", T0, T0, part_key="monologue", kind="relance"
    )
    [(_, (_, row), _)] = client.calls
    assert row["part_key"] == "monologue"
    assert row["kind"] == "relance"


async def test_add_draws_inserts_one_row_per_item_unchosen():
    client = FakeClient()
    await SupabaseStore(client).add_draws(
        "s1", "monologue", [("a2-monologue-001", 1), ("a2-monologue-002", 2)]
    )
    [(table, (op, rows, on_conflict, ignore), _)] = client.calls
    assert (table, op) == ("draws", "upsert")
    assert on_conflict == "session_id,part_key,item_id"
    assert ignore is True
    assert rows == [
        {
            "session_id": "s1",
            "part_key": "monologue",
            "item_id": "a2-monologue-001",
            "version": 1,
            "chosen": False,
        },
        {
            "session_id": "s1",
            "part_key": "monologue",
            "item_id": "a2-monologue-002",
            "version": 2,
            "chosen": False,
        },
    ]


async def test_add_draws_with_no_items_writes_nothing():
    client = FakeClient()
    await SupabaseStore(client).add_draws("s1", "monologue", [])
    assert client.calls == []


async def test_choose_item_marks_only_that_draw():
    client = FakeClient()
    await SupabaseStore(client).choose_item("s1", "monologue", "a2-monologue-002")
    [(table, (op, values), filters)] = client.calls
    assert (table, op, values) == ("draws", "update", {"chosen": True})
    assert filters == [
        ("session_id", "s1"),
        ("part_key", "monologue"),
        ("item_id", "a2-monologue-002"),
    ]


async def test_choose_item_raises_when_no_draw_matches():
    client = FakeClient()
    client.update_rows = []
    with pytest.raises(LookupError):
        await SupabaseStore(client).choose_item("s1", "monologue", "nope")


async def test_get_session_returns_its_exam_definition_ref_and_status():
    client = FakeClient()
    client.select_rows = [
        {
            "exam_definition_ref": "delf-a2-tp@1",
            "mode": "mock",
            "medium": "text",
            "status": "in_progress",
        }
    ]
    store = SupabaseStore(client)
    session = await store.get_session("s1")
    assert session["exam_definition_ref"] == "delf-a2-tp@1"
    assert client.calls[0][2] == [("id", "s1")]


async def test_get_session_raises_when_there_is_none():
    client = FakeClient()
    client.select_rows = []
    with pytest.raises(LookupError):
        await SupabaseStore(client).get_session("s1")


async def test_finish_session_only_moves_a_session_that_is_still_in_progress():
    client = FakeClient()
    await SupabaseStore(client).finish_session("s1", "completed")
    table, op, filters = client.calls[0]
    assert (table, op) == ("sessions", ("update", {"status": "completed"}))
    assert filters == [("id", "s1"), ("status", "in_progress")]
