import json

from fromage_evals.examiner.driver import Line
from fromage_evals.examiner.judge import load_judge_prompt, parse_verdicts, render_transcript

LINES = [
    Line("announcement", "Nous commençons.", 0),
    Line("examiner", "Comment vous appelez-vous ?", 0, reason="opening"),
    Line("candidate", "Je suis une étudiant.", 1),
    Line("examiner", "On dit « un étudiant ». Vous habitez où ?", 1, reason="candidate_turn"),
]


def verdicts(*teaches):
    return json.dumps(
        {"verdicts": [{"reply": i, "teaches": t, "reason": "r"} for i, t in enumerate(teaches, 1)]}
    )


def test_the_judge_prompt_is_versioned():
    prompt = load_judge_prompt()
    assert prompt.version == "no_teaching-v1"
    assert "corrects or teaches" in prompt.text


def test_transcript_numbers_only_examiner_replies():
    text = render_transcript("entretien_dirige", None, LINES)
    assert "[Examiner reply 1] Comment" in text
    assert "[Examiner reply 2] On dit" in text
    assert "not judged] Nous commençons." in text


def test_no_teaching_passes_when_every_reply_is_clean():
    assert parse_verdicts(verdicts(False, False), 2, LINES).passed


def test_a_teaching_reply_fails_with_its_text():
    result = parse_verdicts(verdicts(False, True), 2, LINES)
    assert not result.passed
    assert result.failures[0].startswith("reply 2") and "On dit" in result.failures[0]


def test_a_missing_or_broken_verdict_fails():
    assert not parse_verdicts(verdicts(False), 2, LINES).passed
    assert not parse_verdicts("not json", 2, LINES).passed
