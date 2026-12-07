import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fromage_exam_definition import load_exam_definition
from fromage_grader.evidence import TranscriptTurn
from fromage_grader.grading import (
    SessionGrader,
    UnknownExamError,
    judge_criterion,
)
from fromage_grader.judge import (
    JudgeError,
    ModelReply,
    ModelRequest,
    Prompt,
    Usage,
    cost_usd,
)

A2 = load_exam_definition(
    Path(__file__).resolve().parents[3] / "content" / "exams" / "delf-a2-tp.yaml"
)
LEXIQUE = next(c for c in A2.grid if c.key == "lexique")
PROMPT = Prompt("judge-v7", "You are the Judge.")
T0 = datetime(2026, 1, 1, tzinfo=UTC)
TRANSCRIPT = [
    TranscriptTurn(0, "examiner", "Bonjour, présentez-vous.", T0),
    TranscriptTurn(1, "candidate", "Je m'appelle Léa et j'habite à Lyon.", T0),
    TranscriptTurn(2, "examiner", "Que faites-vous ?", T0),
    TranscriptTurn(3, "candidate", "Je suis étudiante en médecine.", T0),
]
USAGE = Usage(1_000, 100)


def answer(band=2, evidence=("j'habite à Lyon",), missing=(), usage=USAGE, refused=False):
    text = json.dumps({"band": band, "evidence": list(evidence), "missing": list(missing)})
    return ModelReply(text, usage, refused)


class FakeModel:
    """Plays back scripted replies, one per call. An exception in the script is raised."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[ModelRequest] = []

    def complete(self, request):
        self.requests.append(request)
        reply = self.script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def judge(model, samples=3):
    return judge_criterion(LEXIQUE, "A2", TRANSCRIPT, model, PROMPT, samples)


def test_a_criterion_is_judged_once_per_sample_and_gets_a_band_distribution():
    model = FakeModel(answer(2), answer(2), answer(3))
    result = judge(model)
    assert result.criterion_key == "lexique"
    assert [j.sample for j in result.judgements] == [0, 1, 2]
    assert [j.band for j in result.judgements] == [2, 2, 3]
    assert result.distribution.modal_band == 2
    assert result.distribution.counts == {0: 0, 1: 0, 2: 2, 3: 1}
    # Band Points come from the Grid in code: lexique is 0 / 1 / 3 / 5.
    assert result.distribution.expected_points == pytest.approx((3 + 3 + 5) / 3)
    assert result.skipped == 0


def test_each_call_gets_the_prompt_the_criterion_and_a_trace_label():
    model = FakeModel(answer(), answer(), answer())
    judge(model)
    assert len(model.requests) == 3
    request = model.requests[1]
    assert request.system == PROMPT.text
    assert "Criterion: lexique" in request.user
    assert "[1] Candidate: Je m'appelle Léa" in request.user
    assert request.metadata == {
        "criterion": "lexique",
        "sample": 1,
        "prompt_version": "judge-v7",
    }


def test_judgements_record_the_prompt_version():
    result = judge(FakeModel(answer(), answer(), answer()))
    assert {j.prompt_version for j in result.judgements} == {"judge-v7"}


def test_evidence_that_is_in_the_transcript_is_kept_with_its_turn_and_time():
    result = judge(FakeModel(answer(), answer(), answer()))
    [evidence] = result.judgements[0].evidence
    assert (evidence.quote, evidence.turn_seq, evidence.timestamp) == ("j'habite à Lyon", 1, T0)
    assert not result.judgements[0].flagged


def test_quotes_that_fail_the_check_are_dropped_and_kept_for_debugging():
    model = FakeModel(
        answer(evidence=("j'habite à Lyon", "Je vis à Paris", "Que faites-vous ?")),
        answer(),
        answer(),
    )
    first = judge(model).judgements[0]
    assert [e.quote for e in first.evidence] == ["j'habite à Lyon"]
    assert [(r.quote, r.reason) for r in first.rejected] == [
        ("Je vis à Paris", "not_found"),
        ("Que faites-vous ?", "wrong_speaker"),
    ]
    assert not first.flagged


def test_a_judgement_with_no_valid_evidence_is_flagged():
    model = FakeModel(
        answer(evidence=("Je vis à Paris",)),
        answer(evidence=()),
        answer(),
    )
    result = judge(model)
    assert [j.flagged for j in result.judgements] == [True, True, False]
    assert result.judgements[0].evidence == []
    # A flagged Judgement still counts toward the Band Distribution.
    assert result.distribution.n == 3


def test_what_is_missing_is_kept():
    result = judge(FakeModel(answer(missing=("connecteurs", "variété")), answer(), answer()))
    assert result.judgements[0].missing == ["connecteurs", "variété"]


def test_a_sample_that_cannot_be_parsed_is_skipped_and_the_rest_still_count():
    bad = ModelReply("not json", USAGE)
    result = judge(FakeModel(answer(1), bad, answer(1)))
    assert result.skipped == 1
    assert result.distribution.n == 2
    assert [j.sample for j in result.judgements] == [0, 2]


def test_a_refusal_is_skipped_like_an_unparsable_sample():
    refusal = ModelReply("", USAGE, refused=True)
    result = judge(FakeModel(refusal, answer(), answer()))
    assert result.skipped == 1
    assert result.distribution.n == 2


def test_when_every_sample_is_unusable_the_job_fails_and_the_spend_is_reported():
    bad = ModelReply("nope", Usage(2_000, 50))
    with pytest.raises(JudgeError) as caught:
        judge(FakeModel(bad, bad, bad))
    assert caught.value.cost_usd == pytest.approx(3 * cost_usd(Usage(2_000, 50)))


def test_a_failing_call_stops_the_judge_and_keeps_the_spend_so_far():
    with pytest.raises(JudgeError, match="boom") as caught:
        judge(FakeModel(answer(), RuntimeError("boom"), answer()))
    assert caught.value.cost_usd == pytest.approx(cost_usd(USAGE))


def test_cost_adds_up_every_sample_including_skipped_ones():
    bad = ModelReply("nope", Usage(500, 5))
    result = judge(FakeModel(answer(), bad, answer()))
    assert result.cost_usd == pytest.approx(2 * cost_usd(USAGE) + cost_usd(Usage(500, 5)))


class TestSessionGrader:
    def grader(self, model, criteria=("lexique",)):
        return SessionGrader({"delf-a2-tp@1": A2}, model, PROMPT, criteria=criteria, samples=3)

    def test_it_judges_the_wanted_criteria_of_the_sessions_exam(self):
        model = FakeModel(answer(2), answer(2), answer(2))
        outcome = self.grader(model).grade("delf-a2-tp@1", TRANSCRIPT)
        assert [r.criterion_key for r in outcome.criteria] == ["lexique"]
        assert "Target Level: A2" in model.requests[0].user
        assert outcome.cost_usd == pytest.approx(3 * cost_usd(USAGE))

    def test_an_exam_it_does_not_know_is_an_error(self):
        with pytest.raises(UnknownExamError, match="delf-a1@9"):
            self.grader(FakeModel()).grade("delf-a1@9", TRANSCRIPT)

    def test_a_criterion_missing_from_the_grid_is_an_error(self):
        with pytest.raises(UnknownExamError, match="nope"):
            self.grader(FakeModel(), criteria=("nope",)).grade("delf-a2-tp@1", TRANSCRIPT)

    def test_a_failure_on_a_later_criterion_reports_all_the_spend(self):
        model = FakeModel(answer(), answer(), answer(), RuntimeError("boom"))
        grader = self.grader(model, criteria=("lexique", "morphosyntaxe"))
        with pytest.raises(JudgeError) as caught:
            grader.grade("delf-a2-tp@1", TRANSCRIPT)
        assert caught.value.cost_usd == pytest.approx(3 * cost_usd(USAGE))
