"""Band Distribution: repeated Judgements of one Criterion -> Modal Band, Expected Points, spread."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class BandDistribution:
    n: int
    counts: dict[int, int]
    # Most common Band. A tie goes to the lowest tied Band, so the estimate never flatters.
    modal_band: int
    expected_points: float
    # Highest minus lowest Band seen: 0 means the Judge agreed with itself.
    spread: int


def band_distribution(bands: Sequence[int], band_points: Sequence[float]) -> BandDistribution:
    if not bands:
        raise ValueError("Need at least one Judgement")
    if any(not 0 <= b < len(band_points) for b in bands):
        raise ValueError(f"Bands must be within 0-{len(band_points) - 1}")
    tally = Counter(bands)
    counts = {b: tally.get(b, 0) for b in range(len(band_points))}
    top = max(counts.values())
    modal = min(b for b, c in counts.items() if c == top)
    expected = sum(band_points[b] for b in bands) / len(bands)
    return BandDistribution(len(bands), counts, modal, expected, max(bands) - min(bands))
