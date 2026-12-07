from datetime import UTC, datetime
from pathlib import Path

import pytest
from fromage_exam_definition import load_exam_definition
from fromage_grader.evidence import TranscriptTurn
from fromage_grader.judge import (
    JudgementParseError,
    RawJudgement,
    Usage,
    cost_usd,
    load_prompt,
    parse_judgement,
    render_user_message,
)

A2 = load_exam_definition(
    Path(__file__).resolve().parents[3] / "content" / "exams" / "delf-a2-tp.yaml"
)
LEXIQUE = next(c for c in A2.grid if c.key == "lexique")
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def test_parse_reads_band_quotes_and_what_is_missing():
    raw = '{"band": 2, "evidence": ["J\'habite à Lyon"], "missing": ["connecteurs"]}'
    assert parse_judgement(raw) == RawJudgement(2, ["J'habite à Lyon"], ["connecteurs"])


def test_parse_accepts_no_quotes_and_nothing_missing():
    assert parse_judgement('{"band": 0, "evidence": [], "missing": []}') == RawJudgement(0, [], [])


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[]",
        '{"evidence": [], "missing": []}',
        '{"band": 2, "missing": []}',
        '{"band": 2, "evidence": []}',
        '{"band": 4, "evidence": [], "missing": []}',
        '{"band": -1, "evidence": [], "missing": []}',
        '{"band": "2", "evidence": [], "missing": []}',
        '{"band": 2.5, "evidence": [], "missing": []}',
        '{"band": true, "evidence": [], "missing": []}',
        '{"band": 2, "evidence": "a quote", "missing": []}',
        '{"band": 2, "evidence": [1], "missing": []}',
        '{"band": 2, "evidence": [], "missing": [null]}',
    ],
)
def test_parse_rejects_output_that_does_not_fit_the_shape(raw):
    with pytest.raises(JudgementParseError):
        parse_judgement(raw)


def test_the_user_message_carries_the_criterion_its_descriptors_and_the_transcript():
    transcript = [
        TranscriptTurn(0, "examiner", "Bonjour, présentez-vous.", T0),
        TranscriptTurn(1, "candidate", "Je m'appelle Léa.", T0),
    ]
    message = render_user_message(LEXIQUE, "A2", transcript)
    assert "lexique" in message
    assert "A2" in message
    for descriptor in (
        LEXIQUE.descriptors.band_1,
        LEXIQUE.descriptors.band_2,
        LEXIQUE.descriptors.band_3,
    ):
        assert descriptor in message
    assert "[0] Examiner: Bonjour, présentez-vous." in message
    assert "[1] Candidate: Je m'appelle Léa." in message


def test_the_user_message_never_shows_band_points():
    # Points are summed in code (ADR-0004); the Judge only picks a Band.
    message = render_user_message(LEXIQUE, "A2", [TranscriptTurn(0, "candidate", "Oui.", T0)])
    assert "points" not in message.lower()


def test_cost_uses_sonnet_prices():
    assert cost_usd(Usage(input_tokens=1_000_000, output_tokens=0)) == pytest.approx(2.0)
    assert cost_usd(Usage(input_tokens=0, output_tokens=1_000_000)) == pytest.approx(10.0)
    assert cost_usd(Usage(0, 0)) == 0


def test_the_highest_prompt_version_is_loaded_and_named(tmp_path):
    (tmp_path / "judge.v1.md").write_text("one")
    (tmp_path / "judge.v2.md").write_text("two\n")
    (tmp_path / "judge.v10.md").write_text("ten\n")
    (tmp_path / "other.v99.md").write_text("nope")
    prompt = load_prompt(tmp_path)
    assert (prompt.version, prompt.text) == ("judge-v10", "ten")


def test_the_prompt_in_the_repo_is_versioned_and_defines_every_band():
    prompt = load_prompt()
    assert prompt.version.startswith("judge-v")
    for band in ("0", "1", "2", "3"):
        assert f"Band {band}" in prompt.text
    assert "verbatim" in prompt.text.lower()
