"""Plays whole A2 Mocks through the runner with a fake room, Examiner, store and clock."""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pytest
from fromage_agent.content import load_library
from fromage_agent.examiner import ExaminerReply
from fromage_agent.mock import CandidateLeft, CandidateText, MockRunner, parse_room_message
from fromage_agent.protocol_generated import (
    ChooseItem,
    Done,
    ExaminerTyping,
    Ready,
    RoomMessage,
    State,
    Typing,
)
from fromage_agent.usage import ExaminerError, Usage, cost_usd
from fromage_exam_engine import ExamEngine

CONTENT = Path(__file__).resolve().parents[3] / "content"
DEFINITION, ITEMS = load_library(CONTENT).for_ref("delf-a2-tp@1")
USAGE = Usage(1000, 20)


class FakeClock:
    """Time only moves when the runner waits: a Mock plays in no time."""

    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def now(self) -> float:
        return self.t

    def wall(self) -> datetime:
        return datetime.fromtimestamp(self.t).astimezone()

    async def wait_for(self, awaitable, timeout):
        task = asyncio.ensure_future(awaitable)
        await asyncio.sleep(0)
        if task.done():
            return task.result()
        if timeout is None:
            return await task
        self.t += timeout
        task.cancel()
        raise TimeoutError


class FakeStore:
    def __init__(self) -> None:
        self.turns: list[dict] = []
        self.draws: list[tuple[str, list[tuple[str, int]]]] = []
        self.chosen: list[tuple[str, str]] = []
        self.costs: list[float] = []
        self.finished: list[str] = []
        self.fail_turns = 0

    async def next_seq(self, session_id):
        return 0

    async def add_turn(self, session_id, seq, speaker, text, started_at, ended_at, part_key, kind):
        if self.fail_turns:
            self.fail_turns -= 1
            raise RuntimeError("db down")
        self.turns.append(
            {"seq": seq, "speaker": speaker, "text": text, "part_key": part_key, "kind": kind}
        )

    async def add_draws(self, session_id, part_key, items):
        self.draws.append((part_key, items))

    async def choose_item(self, session_id, part_key, item_id):
        self.chosen.append((part_key, item_id))

    async def add_cost(self, session_id, usd, breakdown):
        self.costs.append(usd)

    async def finish_session(self, session_id, status):
        self.finished.append(status)


class FakeExaminer:
    def __init__(self) -> None:
        self.asks: list = []
        self.histories: list = []
        self.fail_next = False

    async def reply(self, session_id, ask, history):
        self.asks.append(ask)
        self.histories.append(list(history))
        if self.fail_next:
            self.fail_next = False
            raise ExaminerError("boom", USAGE)
        return ExaminerReply(f"Question {len(self.asks)} ? Dites-moi plus.", USAGE)


@dataclass
class FakeRoom:
    """Records what the Candidate would see, and lets a script react to it."""

    chats: list[str] = field(default_factory=list)
    messages: list[RoomMessage] = field(default_factory=list)
    on_chat: callable = lambda text: None
    on_message: callable = lambda message: None

    async def send_chat(self, text):
        self.chats.append(text)
        self.on_chat(text)

    async def send_message(self, message):
        self.messages.append(message)
        self.on_message(message)

    @property
    def states(self) -> list[State]:
        return [m.root for m in self.messages if isinstance(m.root, State)]

    def wire(self) -> list[str]:
        """Everything sent on either topic, as it goes over the wire."""
        return [*self.chats, *(m.model_dump_json() for m in self.messages)]


def build(seed="seed-1", **kwargs):
    clock = FakeClock()
    room, store, examiner = FakeRoom(), FakeStore(), FakeExaminer()
    engine = ExamEngine(DEFINITION, ITEMS, seed, kwargs.pop("config", None))
    runner = MockRunner("s1", engine, examiner, store, room, clock, ITEMS)
    inbox: asyncio.Queue = asyncio.Queue()
    return runner, inbox, room, store, examiner, clock


def candidate_script(inbox, room, answers=3):
    """A Candidate who picks the first card, is ready at once, and answers a few questions."""
    said = {"n": 0, "chose": False}

    def on_message(message):
        match message.root:
            case State(phase=phase) if phase.value == "draw" and not said["chose"]:
                said["chose"] = True
                for draw in message.root.draws:
                    inbox.put_nowait(
                        RoomMessage(
                            ChooseItem(
                                type="choose_item",
                                part=draw.part.root,
                                item_id=draw.cards[0].item_id,
                            )
                        )
                    )
            case State(phase=phase) if phase.value == "prep":
                inbox.put_nowait(RoomMessage(Ready(type="ready")))
            case State(phase=phase, part=part) if phase.value == "part":
                said["n"] = 0
                if part.root == "monologue_suivi":
                    inbox.put_nowait(CandidateText("Je parle de mon sujet. " * 10))
                    inbox.put_nowait(RoomMessage(Done(type="done")))

    def on_chat(text):
        if "?" in text and said["n"] < answers:
            said["n"] += 1
            inbox.put_nowait(CandidateText(f"Ma réponse {said['n']}."))

    room.on_message, room.on_chat = on_message, on_chat


async def play(runner, inbox):
    await asyncio.wait_for(runner.run(inbox), timeout=5)


async def test_plays_a_whole_a2_mock_to_completion():
    runner, inbox, room, store, examiner, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)

    assert store.finished == ["completed"]
    assert next(s.phase.value for s in room.states) == "draw"
    assert room.states[-1].phase.value == "ended"
    phases = [s.phase.value for s in room.states]
    assert phases.index("prep") < phases.index("part")
    parts = [s.part.root for s in room.states if s.part]
    assert list(dict.fromkeys(parts)) == [p.key for p in DEFINITION.parts]
    # the Examiner was asked in every Part, each time with that Part's Item
    assert {a.part for a in examiner.asks} == {p.key for p in DEFINITION.parts}
    assert all(a.item is not None for a in examiner.asks)
    assert store.costs and all(c == pytest.approx(cost_usd(USAGE)) for c in store.costs)


async def test_saves_every_turn_in_order_with_part_and_kind():
    runner, inbox, room, store, _, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)

    assert [t["seq"] for t in store.turns] == list(range(len(store.turns)))
    kinds = {t["kind"] for t in store.turns}
    assert {"reply", "transition"} <= kinds
    first_part_turns = [t for t in store.turns if t["part_key"] == "entretien_dirige"]
    assert first_part_turns[0]["kind"] == "transition"  # the announcement
    assert {t["speaker"] for t in first_part_turns} == {"examiner", "candidate"}
    # every Examiner line the Candidate saw is in the Transcript
    seen = [t["text"] for t in store.turns if t["speaker"] == "examiner"]
    assert seen == room.chats


async def test_saves_the_draws_and_the_candidates_choices():
    runner, inbox, room, store, _, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)

    by_part = dict(store.draws)
    assert set(by_part) == {"monologue_suivi", "exercice_en_interaction"}
    versions = {i.root.id.root: i.root.version for i in ITEMS}
    for offered in by_part.values():
        assert len(offered) == 2
        assert all(versions[item_id] == v for item_id, v in offered)
    draw_state = next(s for s in room.states if s.phase.value == "draw")
    assert sorted(store.chosen) == sorted(
        (d.part.root, d.cards[0].item_id) for d in draw_state.draws
    )
    assert room.states[-1].chosen == {part: item for part, item in store.chosen}


async def test_state_carries_server_timestamps_for_deadlines():
    runner, inbox, room, _, _, clock = build()
    start = clock.now()
    candidate_script(inbox, room)
    await play(runner, inbox)

    prep = next(s for s in room.states if s.phase.value == "prep")
    assert prep.deadline.root - prep.started_at.root == 600_000
    assert prep.started_at.root == int(start * 1000)
    part_one = next(s for s in room.states if s.part and s.part.root == "entretien_dirige")
    assert part_one.deadline.root - part_one.started_at.root == 90_000


async def test_every_state_says_when_it_was_sent():
    """The browser measures its clock offset from `sent_at`, and drops a state older than one it holds."""
    runner, inbox, room, _, _, clock = build()
    start = clock.now()
    candidate_script(inbox, room)
    await play(runner, inbox)

    sent = [s.sent_at.root for s in room.states]
    assert sent == sorted(sent)
    assert sent[0] >= int(start * 1000)
    assert all(s.sent_at.root >= s.started_at.root for s in room.states)


async def test_no_message_on_either_topic_carries_examiner_only_data():
    runner, inbox, room, _store, examiner, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)

    briefs_text = " ".join(getattr(i.root, "candidate_brief", "") or "" for i in ITEMS).lower()
    secrets = set()
    for item in ITEMS:
        variant = item.root
        data = getattr(variant, "examiner_only_data", None)
        if not data:
            continue
        leaves = [s for s in _strings(data) if len(s) >= 5 and s.lower() not in briefs_text]
        secrets.update(leaves)
    assert secrets, "the A2 content should have Examiner-only Data to protect"
    sent = "\n".join(room.wire())
    assert not [s for s in secrets if s in sent]
    # the Examiner itself did get the data of the Item it was playing
    interaction = [a for a in examiner.asks if a.part == "exercice_en_interaction"]
    assert any(a.item.examiner_only_data for a in interaction)
    # and what the Candidate saw of the Draw is the brief and nothing else
    briefs = {
        i.root.id.root: i.root.candidate_brief for i in ITEMS if hasattr(i.root, "candidate_brief")
    }
    for state in room.states:
        for draw in state.draws:
            for card in draw.cards:
                assert card.candidate_brief == briefs[card.item_id]
                assert set(json.loads(card.model_dump_json())) == {"item_id", "candidate_brief"}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


async def test_a_silent_candidate_gets_the_relance_steps_then_the_next_question():
    runner, inbox, room, store, _examiner, _ = build()
    candidate_script(inbox, room, answers=0)
    await play(runner, inbox)

    kinds = [t["kind"] for t in store.turns if t["part_key"] == "entretien_dirige"]
    assert kinds.count("relance") >= 3  # repeat, simplify, reformulate
    assert "move_on" in kinds
    assert store.finished == ["completed"]


async def test_repeating_a_question_says_it_word_for_word_and_simplifying_shortens_it():
    runner, inbox, room, store, _examiner, _ = build()
    candidate_script(inbox, room, answers=0)
    await play(runner, inbox)

    relances = [t["text"] for t in store.turns if t["kind"] == "relance"][:2]
    assert relances[0] == "Question 1 ? Dites-moi plus."
    assert relances[1] == "Dites-moi plus."


async def test_examiner_gets_only_the_current_parts_turns():
    runner, inbox, room, _, examiner, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)

    second = next(i for i, a in enumerate(examiner.asks) if a.part == "monologue_suivi")
    assert examiner.histories[second] == [] or all(
        "Ma réponse" not in t.text for t in examiner.histories[second]
    )
    reply = next((i, a) for i, a in enumerate(examiner.asks) if a.reason == "candidate_turn")
    # the Candidate message being answered is not repeated in the history
    assert all(t.text != reply[1].candidate_text for t in examiner.histories[reply[0]][-1:])


async def test_a_failed_examiner_call_does_not_stop_the_mock():
    runner, inbox, room, store, examiner, _ = build()
    candidate_script(inbox, room)
    examiner.fail_next = True
    await play(runner, inbox)

    assert store.finished == ["completed"]
    assert any("erreur" in c.lower() for c in room.chats)
    assert not any("erreur" in t["text"].lower() for t in store.turns)
    assert store.costs  # the failed call still cost tokens


async def test_a_turn_that_cannot_be_saved_does_not_stop_the_mock():
    runner, inbox, room, store, _, _ = build()
    candidate_script(inbox, room)
    store.fail_turns = 2
    await play(runner, inbox)

    assert store.finished == ["completed"]
    assert [t["seq"] for t in store.turns] == list(range(len(store.turns)))


async def test_the_candidate_leaving_mid_mock_abandons_the_session():
    runner, inbox, room, store, _, _ = build()
    candidate_script(inbox, room)
    inbox.put_nowait(CandidateLeft())
    await play(runner, inbox)

    assert store.finished == ["abandoned"]
    assert runner.ended


async def test_the_candidate_leaving_after_the_end_does_not_change_the_status():
    runner, inbox, room, store, _, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)
    await runner.abandon()

    assert store.finished == ["completed"]


async def test_ignores_invalid_choices_and_messages_out_of_phase():
    runner, _inbox, room, store, _, _ = build()
    await runner.start()
    await runner.handle(
        RoomMessage(ChooseItem(type="choose_item", part="monologue_suivi", item_id="nope"))
    )
    await runner.handle(
        RoomMessage(ChooseItem(type="choose_item", part="entretien_dirige", item_id="x"))
    )
    await runner.handle(RoomMessage(Ready(type="ready")))
    await runner.handle(RoomMessage(Typing(type="typing")))
    await runner.handle(RoomMessage(Done(type="done")))
    assert store.chosen == []
    assert room.states[-1].phase.value == "draw"


async def test_the_examiner_typing_indicator_brackets_each_call():
    runner, inbox, room, _, _, _ = build()
    candidate_script(inbox, room)
    await play(runner, inbox)

    flags = [m.root.typing for m in room.messages if isinstance(m.root, ExaminerTyping)]
    assert flags and flags[0] is True and len(flags) % 2 == 0
    assert all(a is True and b is False for a, b in zip(flags[::2], flags[1::2]))


async def test_waits_for_the_next_deadline_instead_of_busy_looping():
    runner, inbox, room, _, _, clock = build()
    waits = []
    original = clock.wait_for

    async def spy(awaitable, timeout):
        waits.append(timeout)
        return await original(awaitable, timeout)

    clock.wait_for = spy
    candidate_script(inbox, room, answers=0)
    await play(runner, inbox)

    timeouts = [w for w in waits if w is not None]
    assert timeouts and max(timeouts) >= 60  # sleeps through Prep Time-sized gaps, not polling
    assert len(waits) < 200


def test_parses_valid_room_messages_and_drops_the_rest():
    assert isinstance(parse_room_message('{"type":"ready"}').root, Ready)
    assert parse_room_message('{"type":"choose_item","part":"monologue_suivi","item_id":"x"}')
    assert parse_room_message('{"type":"nope"}') is None
    assert parse_room_message('{"type":"ready","extra":1}') is None
    assert parse_room_message("not json") is None
