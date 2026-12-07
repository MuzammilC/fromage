"""Supabase adapter (service role) for grading jobs and the Transcript they grade."""

import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fromage_grader.evidence import TranscriptTurn
from fromage_grader.grading import CriterionResult
from fromage_grader.jobs import GradingJob
from supabase import Client, create_client


def create_store() -> "SupabaseJobStore":
    client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    return SupabaseJobStore(client)


class SupabaseJobStore:
    """Every status change is conditional on the status before it, so a late or repeated call
    cannot undo or duplicate work. The database trigger enforces the same transitions."""

    def __init__(self, client: Client, now: Callable[[], datetime] | None = None) -> None:
        self._client = client
        self._now = now or (lambda: datetime.now(UTC))

    def _move(self, job_id: str, from_status: str, values: dict[str, Any]) -> list[dict]:
        """Update the job only if it is still `from_status`. Returns the rows it changed."""
        res = (
            self._client.table("grading_jobs")
            .update(values)
            .eq("id", job_id)
            .eq("status", from_status)
            .execute()
        )
        return res.data

    def claim(self, job_id: str) -> GradingJob | None:
        rows = self._move(job_id, "pending", {"status": "running"})
        if not rows:
            return None
        return GradingJob(id=rows[0]["id"], session_id=rows[0]["session_id"])

    def load_transcript(self, session_id: str) -> list[TranscriptTurn]:
        res = (
            self._client.table("transcript_turns")
            .select("seq, speaker, text, started_at")
            .eq("session_id", session_id)
            .order("seq")
            .execute()
        )
        if not res.data:
            raise LookupError(f"Session {session_id} has no Transcript")
        return [
            TranscriptTurn(
                seq=row["seq"],
                speaker=row["speaker"],
                text=row["text"],
                started_at=datetime.fromisoformat(row["started_at"]),
            )
            for row in res.data
        ]

    def load_exam_ref(self, session_id: str) -> str:
        res = (
            self._client.table("sessions")
            .select("exam_definition_ref")
            .eq("id", session_id)
            .limit(1)
            .execute()
        )
        if not res.data:
            raise LookupError(f"No Session {session_id}")
        return res.data[0]["exam_definition_ref"]

    def save_judgements(self, session_id: str, result: CriterionResult) -> None:
        """Insert each sample once. A sample that is already there is left as it was, so
        running the same job again never duplicates or rewrites a Judgement."""
        rows = [
            {
                "session_id": session_id,
                "criterion_key": result.criterion_key,
                "sample": j.sample,
                "band": j.band,
                "evidence": [
                    {"quote": e.quote, "turn_seq": e.turn_seq, "timestamp": e.timestamp.isoformat()}
                    for e in j.evidence
                ],
                "rejected_quotes": [{"quote": r.quote, "reason": r.reason} for r in j.rejected],
                "missing": j.missing,
                "flagged": j.flagged,
                "prompt_version": j.prompt_version,
                "model": j.model,
            }
            for j in result.judgements
        ]
        (
            self._client.table("judgements")
            .upsert(rows, on_conflict="session_id,criterion_key,sample", ignore_duplicates=True)
            .execute()
        )
        d = result.distribution
        distribution = {
            "session_id": session_id,
            "criterion_key": result.criterion_key,
            "n": d.n,
            "counts": {str(band): count for band, count in d.counts.items()},
            "modal_band": d.modal_band,
            "expected_points": d.expected_points,
            "spread": d.spread,
        }
        (
            self._client.table("band_distributions")
            .upsert([distribution], on_conflict="session_id,criterion_key", ignore_duplicates=True)
            .execute()
        )

    def add_cost(self, session_id: str, usd: float, breakdown: dict[str, float]) -> None:
        self._client.rpc(
            "add_session_cost",
            {"p_session_id": session_id, "p_usd": usd, "p_breakdown": breakdown},
        ).execute()

    def complete(self, job_id: str, result: dict[str, Any]) -> bool:
        return bool(self._move(job_id, "running", {"status": "done", "result": result}))

    def fail(self, job_id: str, error: str) -> None:
        self._move(job_id, "running", {"status": "failed", "error": error})

    def pending_job_ids(self, older_than: timedelta) -> list[str]:
        res = (
            self._client.table("grading_jobs")
            .select("id")
            .eq("status", "pending")
            .lt("created_at", (self._now() - older_than).isoformat())
            .execute()
        )
        return [row["id"] for row in res.data]
