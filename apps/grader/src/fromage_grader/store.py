"""Supabase adapter (service role) for grading jobs and the Transcript they grade."""

import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fromage_grader.evidence import TranscriptTurn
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
