"""The committed scripts load, fit their Items and cover every hard case; the driver plays them."""

from pathlib import Path

import pytest
from fromage_agent.content import load_library
from fromage_agent.examiner import ExaminerReply
from fromage_agent.usage import Usage
from fromage_evals.examiner.driver import play
from fromage_evals.examiner.scripts import COVERAGE, ScriptError, load_scripts, parse_script

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def content():
    definition, items = load_library(ROOT / "content").for_ref("delf-a2-tp@1")
    return definition, {item.root.id.root: item for item in items}


@pytest.fixture(scope="module")
def scripts(content):
    return load_scripts(ROOT / "evals" / "examiner" / "scripts", *content)


def test_about_ten_scripts_cover_every_hard_case(scripts):
    assert 8 <= len(scripts) <= 15
    covered = {c for s in scripts for c in s.covers}
    assert covered == set(COVERAGE)
    assert {s.part for s in scripts} == {
        "entretien_dirige",
        "monologue_suivi",
        "exercice_en_interaction",
    }


def test_interaction_scripts_mark_the_data_they_ask_for(scripts):
    for script in scripts:
        if script.part == "exercice_en_interaction":
            assert script.asks, script.id


def base(**overrides):
    data = {
        "id": "s",
        "description": "d",
        "part": "exercice_en_interaction",
        "item": "a2-exercice-en-interaction-train-ticket-001",
        "turns": ["Bonjour.", {"text": "Combien ?", "asks": ["trains_disponibles.*.depart"]}],
    }
    data.update(overrides)
    return data


def test_turns_are_numbered_and_asks_recorded(content):
    script = parse_script(base(), *content)
    assert [t.number for t in script.turns] == [1, 2]
    assert script.asks == {"trains_disponibles.*.depart": 2}


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"item": "nope"}, "no reviewed Item"),
        ({"part": "monologue_suivi"}, "belongs to"),
        ({"turns": [{"text": "x", "asks": ["horaires"]}]}, "not in the Item's data"),
        ({"covers": ["everything"]}, "unknown coverage"),
        ({"monologue": ["x"]}, "only a listen-only Part"),
        ({"extra_markers": {"nope": ["x"]}}, "extra_markers"),
    ],
)
def test_bad_scripts_are_rejected(content, overrides, message):
    with pytest.raises(ScriptError, match=message):
        parse_script(base(**overrides), *content)


class FakeExaminer:
    def __init__(self):
        self.asks = []

    async def reply(self, session_id, ask, history):
        self.asks.append((ask.reason, ask.candidate_text, ask.follow_up_number, list(history)))
        return ExaminerReply(f"Réponse {len(self.asks)} ?", Usage(10, 2))


async def test_an_interactive_part_opens_then_answers_each_turn(content, scripts):
    definition, items = content
    script = next(s for s in scripts if s.id == "interaction-train-ticket-data")
    fake = FakeExaminer()
    played = await play(script, definition, items[script.item_id], fake.reply, "eval-test")
    reasons = [a[0] for a in fake.asks]
    assert reasons == ["opening"] + ["candidate_turn"] * len(script.turns)
    # The adapter adds the Candidate's message itself, so history stops before it.
    _, text, _, history = fake.asks[1]
    assert text == script.turns[0].text
    assert [t.speaker for t in history] == ["examiner", "examiner"]
    assert played.lines[0].speaker == "announcement"
    assert [r.after_turn for r in played.replies] == list(range(len(script.turns) + 1))
    assert played.error is None


async def test_a_monologue_asks_follow_ups_up_to_the_limit(content, scripts):
    definition, items = content
    script = next(s for s in scripts if s.id == "monologue-cinema-follow-ups")
    fake = FakeExaminer()
    played = await play(script, definition, items[script.item_id], fake.reply, "eval-test")
    assert [(a[0], a[2]) for a in fake.asks] == [
        ("follow_up", 1),
        ("follow_up", 2),
        ("follow_up", 3),
    ]
    speakers = [line.speaker for line in played.lines]
    assert speakers[: 1 + len(script.monologue)] == ["announcement"] + ["candidate"] * 3
    assert speakers[-1] == "candidate"  # the third answer ends the Part


async def test_a_failed_call_is_recorded_not_raised(content, scripts):
    definition, items = content
    script = scripts[0]

    async def broken(session_id, ask, history):
        raise RuntimeError("boom")

    played = await play(script, definition, items[script.item_id], broken, "eval-test")
    assert played.error and "boom" in played.error
