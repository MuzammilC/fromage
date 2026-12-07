"""Grading jobs: the run that moves a job pending -> running -> done | failed.

`grading_jobs` in Supabase is the source of truth (ADR-0006), and a trigger there enforces the
transitions. A job is claimed with a compare-and-set from `pending` to `running`, so a job that
two triggers (the webhook and the cron) start at once still runs once and writes one result.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, Protocol

from fromage_grader.evidence import TranscriptTurn

JobStatus = Literal["pending", "running", "done", "failed"]
JobOutcome = Literal["done", "failed", "skipped"]

# The webhook starts a job within seconds. A job still pending after this long was missed.
STUCK_AFTER = timedelta(minutes=2)


@dataclass(frozen=True)
class GradingJob:
    id: str
    session_id: str


class Span(Protocol):
    def update(self, **fields: Any) -> None: ...


Trace = Callable[[GradingJob], AbstractContextManager[Span]]


class JobStore(Protocol):
    def claim(self, job_id: str) -> GradingJob | None:
        """Move a `pending` job to `running`. None if it was not pending."""

    def load_transcript(self, session_id: str) -> list[TranscriptTurn]: ...

    def complete(self, job_id: str, result: dict[str, Any]) -> bool:
        """Write the result and move a `running` job to `done`. False if it was not running."""

    def fail(self, job_id: str, error: str) -> None:
        """Move a `running` job to `failed`, keeping the reason."""

    def pending_job_ids(self, older_than: timedelta) -> list[str]: ...


def placeholder_result(transcript: Sequence[TranscriptTurn]) -> dict[str, Any]:
    """Stands in for the Judge until it exists."""
    return {
        "judge": "placeholder",
        "turns": len(transcript),
        "candidate_turns": sum(t.speaker == "candidate" for t in transcript),
    }


def run_job(job_id: str, store: JobStore, trace: Trace) -> JobOutcome:
    """Run one grading job. Safe to call again for the same job: only the first call works."""
    job = store.claim(job_id)
    if job is None:
        return "skipped"
    with trace(job) as span:
        try:
            transcript = store.load_transcript(job.session_id)
            written = store.complete(job.id, placeholder_result(transcript))
        except Exception as exc:  # noqa: BLE001 - any failure must be recorded on the job
            message = f"{type(exc).__name__}: {exc}"
            store.fail(job.id, message)
            span.update(level="ERROR", status_message=message, output={"outcome": "failed"})
            return "failed"
        outcome: JobOutcome = "done" if written else "skipped"
        span.update(output={"outcome": outcome})
        return outcome


def respawn_pending(
    store: JobStore, spawn: Callable[[str], object], older_than: timedelta = STUCK_AFTER
) -> list[str]:
    """Start every job stuck in `pending`. Returns the job ids it started."""
    job_ids = store.pending_job_ids(older_than)
    for job_id in job_ids:
        spawn(job_id)
    return job_ids
