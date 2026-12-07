"""Grading jobs: the run that moves a job pending -> running -> done | failed.

`grading_jobs` in Supabase is the source of truth (ADR-0006), and a trigger there enforces the
transitions. A job is claimed with a compare-and-set from `pending` to `running`, so a job that
two triggers (the webhook and the cron) start at once still runs once and writes one result.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, Protocol

from fromage_grader.evidence import TranscriptTurn
from fromage_grader.grading import CriterionResult, GradeOutcome
from fromage_grader.judge import JudgeError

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


class Grader(Protocol):
    def grade(self, exam_ref: str, transcript: Sequence[TranscriptTurn]) -> GradeOutcome:
        """Judge the Session's Criteria. Raises if it cannot."""


class JobStore(Protocol):
    def claim(self, job_id: str) -> GradingJob | None:
        """Move a `pending` job to `running`. None if it was not pending."""

    def load_transcript(self, session_id: str) -> list[TranscriptTurn]: ...

    def load_exam_ref(self, session_id: str) -> str:
        """The Session's Exam Definition ref, for example `delf-a2-tp@1`."""

    def save_judgements(self, session_id: str, result: CriterionResult) -> None:
        """Store a Criterion's Judgements and Band Distribution. Writing them again is a no-op."""

    def add_cost(self, session_id: str, usd: float, breakdown: dict[str, float]) -> None:
        """Add to the Session's cost."""

    def complete(self, job_id: str, result: dict[str, Any]) -> bool:
        """Write the result and move a `running` job to `done`. False if it was not running."""

    def fail(self, job_id: str, error: str) -> None:
        """Move a `running` job to `failed`, keeping the reason."""

    def pending_job_ids(self, older_than: timedelta) -> list[str]: ...


def job_result(outcome: GradeOutcome) -> dict[str, Any]:
    """A short summary for `grading_jobs.result`. The Judgements themselves live in their own
    tables, with their Evidence."""
    versions = {j.prompt_version for r in outcome.criteria for j in r.judgements}
    return {
        "judge": ", ".join(sorted(versions)),
        "cost_usd": outcome.cost_usd,
        "criteria": {
            r.criterion_key: {
                "modal_band": r.distribution.modal_band,
                "expected_points": r.distribution.expected_points,
                "n": r.distribution.n,
                "spread": r.distribution.spread,
                "flagged": sum(j.flagged for j in r.judgements),
                "skipped": r.skipped,
            }
            for r in outcome.criteria
        },
    }


def run_job(job_id: str, store: JobStore, trace: Trace, grader: Grader) -> JobOutcome:
    """Run one grading job. Safe to call again for the same job: only the first call works."""
    job = store.claim(job_id)
    if job is None:
        return "skipped"
    with trace(job) as span:
        try:
            transcript = store.load_transcript(job.session_id)
            outcome = grader.grade(store.load_exam_ref(job.session_id), transcript)
            for criterion in outcome.criteria:
                store.save_judgements(job.session_id, criterion)
            store.add_cost(job.session_id, outcome.cost_usd, {"judge": outcome.cost_usd})
            written = store.complete(job.id, job_result(outcome))
        except Exception as exc:  # noqa: BLE001 - any failure must be recorded on the job
            message = f"{type(exc).__name__}: {exc}"
            spent = exc.cost_usd if isinstance(exc, JudgeError) else 0.0
            if spent:
                # Tokens spent before the failure still cost money. A second failure here
                # must not hide the first.
                with suppress(Exception):
                    store.add_cost(job.session_id, spent, {"judge": spent})
            store.fail(job.id, message)
            span.update(level="ERROR", status_message=message, output={"outcome": "failed"})
            return "failed"
        outcome_name: JobOutcome = "done" if written else "skipped"
        span.update(output={"outcome": outcome_name})
        return outcome_name


def respawn_pending(
    store: JobStore, spawn: Callable[[str], object], older_than: timedelta = STUCK_AFTER
) -> list[str]:
    """Start every job stuck in `pending`. Returns the job ids it started."""
    job_ids = store.pending_job_ids(older_than)
    for job_id in job_ids:
        spawn(job_id)
    return job_ids
