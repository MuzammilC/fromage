"""Estimated Score: Band Points summed from the Grid in code, never by an LLM (ADR-0004)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fromage_exam_definition.generated import Criterion

BAND_COUNT = 4


class UnknownCriterionError(ValueError):
    """A Judgement names a Criterion that is not in the Grid."""


@dataclass(frozen=True)
class ScoreEstimate:
    total: float
    points: dict[str, float]
    # Criteria with no Judgement at all.
    missing: list[str]
    # Criteria whose Judgement carries no Band (the Judge could not assess it).
    not_assessed: list[str]


def estimate_score(grid: Sequence[Criterion], bands: Mapping[str, int | None]) -> ScoreEstimate:
    """Sum Band Points over the Grid. Missing and not-assessed Criteria score 0 and are reported."""
    known = {c.key for c in grid}
    unknown = sorted(set(bands) - known)
    if unknown:
        raise UnknownCriterionError(f"Criteria not in the Grid: {', '.join(unknown)}")
    points: dict[str, float] = {}
    missing: list[str] = []
    not_assessed: list[str] = []
    for criterion in grid:
        if criterion.key not in bands:
            missing.append(criterion.key)
            points[criterion.key] = 0
            continue
        band = bands[criterion.key]
        if band is None:
            not_assessed.append(criterion.key)
            points[criterion.key] = 0
            continue
        if not 0 <= band < BAND_COUNT:
            raise ValueError(f"Band {band} for {criterion.key} is outside 0-{BAND_COUNT - 1}")
        points[criterion.key] = criterion.band_points[band]
    return ScoreEstimate(sum(points.values()), points, missing, not_assessed)
