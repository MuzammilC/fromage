"""Grading a Session with the Judge: sample each Criterion, check the Evidence, tally the Bands."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fromage_exam_definition import ExamDefinition
from fromage_exam_definition.generated import Criterion

from fromage_grader.distribution import BandDistribution, band_distribution
from fromage_grader.evidence import (
    Evidence,
    RejectedQuote,
    TranscriptTurn,
    validate_evidence,
)
from fromage_grader.judge import (
    JUDGE_MODEL,
    JudgeError,
    JudgementParseError,
    Model,
    ModelRequest,
    Prompt,
    cost_usd,
    parse_judgement,
    render_user_message,
)
from fromage_grader.judge import SCHEMA as JUDGE_SCHEMA

SAMPLES = 3
"""ADR-0004: each Criterion is judged this many times to get a Band Distribution."""
# The Criteria the Judge rates so far. The others join in later tickets.
JUDGED_CRITERIA = ("lexique",)


class UnknownExamError(LookupError):
    """The Session's Exam Definition, or a Criterion in its Grid, is not known."""


@dataclass(frozen=True)
class Judgement:
    """One sample: a Band with the Evidence that survived the check."""

    sample: int
    band: int
    evidence: list[Evidence]
    rejected: list[RejectedQuote]
    missing: list[str]
    # True when no quote survived the Evidence check: the Band has nothing to back it up.
    flagged: bool
    prompt_version: str
    model: str


@dataclass(frozen=True)
class CriterionResult:
    criterion_key: str
    judgements: list[Judgement]
    distribution: BandDistribution
    # Samples thrown away because the Judge's answer was unusable.
    skipped: int
    cost_usd: float


@dataclass(frozen=True)
class GradeOutcome:
    criteria: list[CriterionResult]
    cost_usd: float


def judge_criterion(
    criterion: Criterion,
    level: str,
    transcript: Sequence[TranscriptTurn],
    model: Model,
    prompt: Prompt,
    samples: int = SAMPLES,
) -> CriterionResult:
    """Judge one Criterion `samples` times. A sample the Judge answers badly is skipped; if none
    is usable, or a call fails, this raises a `JudgeError` that carries the cost so far."""
    user = render_user_message(criterion, level, transcript)
    judgements: list[Judgement] = []
    skipped = 0
    spent = 0.0
    for sample in range(samples):
        request = ModelRequest(
            system=prompt.text,
            user=user,
            schema=JUDGE_SCHEMA,
            metadata={
                "criterion": criterion.key,
                "sample": sample,
                "prompt_version": prompt.version,
            },
        )
        try:
            reply = model.complete(request)
        except Exception as error:
            raise JudgeError(f"{type(error).__name__}: {error}", spent) from error
        spent += cost_usd(reply.usage)
        try:
            if reply.refused:
                raise JudgementParseError("the Judge refused")
            raw = parse_judgement(reply.text)
        except JudgementParseError:
            skipped += 1
            continue
        check = validate_evidence(raw.quotes, transcript)
        judgements.append(
            Judgement(
                sample=sample,
                band=raw.band,
                evidence=check.valid,
                rejected=check.rejected,
                missing=raw.missing,
                flagged=not check.valid,
                prompt_version=prompt.version,
                model=JUDGE_MODEL,
            )
        )
    if not judgements:
        raise JudgeError(f"No usable Judgement of {criterion.key} in {samples} samples", spent)
    distribution = band_distribution([j.band for j in judgements], criterion.band_points)
    return CriterionResult(criterion.key, judgements, distribution, skipped, spent)


class SessionGrader:
    """Judges the wanted Criteria of a Session against its Exam Definition's Grid."""

    def __init__(
        self,
        definitions: Mapping[str, ExamDefinition],
        model: Model,
        prompt: Prompt,
        criteria: Sequence[str] = JUDGED_CRITERIA,
        samples: int = SAMPLES,
    ) -> None:
        self._definitions = definitions
        self._model = model
        self._prompt = prompt
        self._criteria = tuple(criteria)
        self._samples = samples

    def grade(self, exam_ref: str, transcript: Sequence[TranscriptTurn]) -> GradeOutcome:
        definition = self._definitions.get(exam_ref)
        if definition is None:
            raise UnknownExamError(f"Unknown Exam Definition {exam_ref}")
        grid = {c.key: c for c in definition.grid}
        for key in self._criteria:
            if key not in grid:
                raise UnknownExamError(f"{exam_ref} has no Criterion {key}")
        results: list[CriterionResult] = []
        spent = 0.0
        for key in self._criteria:
            try:
                result = judge_criterion(
                    grid[key],
                    definition.level.value,
                    transcript,
                    self._model,
                    self._prompt,
                    self._samples,
                )
            except JudgeError as error:
                raise JudgeError(str(error), spent + error.cost_usd) from error
            results.append(result)
            spent += result.cost_usd
        return GradeOutcome(results, spent)
