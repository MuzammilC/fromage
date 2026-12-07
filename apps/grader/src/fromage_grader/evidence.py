"""Evidence validation: every quote must be an exact substring of one Candidate turn."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

RejectReason = Literal["empty", "not_found", "wrong_speaker"]


@dataclass(frozen=True)
class TranscriptTurn:
    seq: int
    speaker: str
    text: str
    started_at: datetime


@dataclass(frozen=True)
class Evidence:
    quote: str
    turn_seq: int
    timestamp: datetime


@dataclass(frozen=True)
class RejectedQuote:
    quote: str
    reason: RejectReason


@dataclass(frozen=True)
class EvidenceCheck:
    valid: list[Evidence]
    rejected: list[RejectedQuote]


def validate_evidence(
    quotes: Sequence[str],
    transcript: Sequence[TranscriptTurn],
    speaker: str = "candidate",
) -> EvidenceCheck:
    """Match each quote to the first `speaker` turn containing it verbatim.

    Matching is exact: case, accents and punctuation must be identical, and a quote
    cannot span turns. Failures are returned, never dropped.
    """
    valid: list[Evidence] = []
    rejected: list[RejectedQuote] = []
    for quote in quotes:
        if not quote.strip():
            rejected.append(RejectedQuote(quote, "empty"))
            continue
        turn = next((t for t in transcript if t.speaker == speaker and quote in t.text), None)
        if turn:
            valid.append(Evidence(quote, turn.seq, turn.started_at))
            continue
        said_by_other = any(quote in t.text for t in transcript)
        rejected.append(RejectedQuote(quote, "wrong_speaker" if said_by_other else "not_found"))
    return EvidenceCheck(valid, rejected)
