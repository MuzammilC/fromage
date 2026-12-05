"""Supabase adapter (service role) for transcript turns, Draws and Session cost."""

import os
from datetime import datetime
from typing import Literal

from supabase import AsyncClient, acreate_client

UNIQUE_VIOLATION = "23505"

TurnKind = Literal["reply", "transition", "relance", "move_on"]
SessionEnd = Literal["completed", "abandoned"]


async def create_store() -> "SupabaseStore":
    client = await acreate_client(
        os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    )
    return SupabaseStore(client)


class SupabaseStore:
    def __init__(self, client: AsyncClient) -> None:
        self._client = client

    async def next_seq(self, session_id: str) -> int:
        res = (
            await self._client.table("transcript_turns")
            .select("seq")
            .eq("session_id", session_id)
            .order("seq", desc=True)
            .limit(1)
            .execute()
        )
        return res.data[0]["seq"] + 1 if res.data else 0

    async def add_turn(
        self,
        session_id: str,
        seq: int,
        speaker: str,
        text: str,
        started_at: datetime,
        ended_at: datetime | None,
        part_key: str | None = None,
        kind: TurnKind = "reply",
    ) -> None:
        await (
            self._client.table("transcript_turns")
            .insert(
                {
                    "session_id": session_id,
                    "seq": seq,
                    "speaker": speaker,
                    "text": text,
                    "part_key": part_key,
                    "kind": kind,
                    "started_at": started_at.isoformat(),
                    "ended_at": ended_at.isoformat() if ended_at else None,
                }
            )
            .execute()
        )

    async def add_cost(self, session_id: str, usd: float, breakdown: dict[str, float]) -> None:
        await self._client.rpc(
            "add_session_cost",
            {"p_session_id": session_id, "p_usd": usd, "p_breakdown": breakdown},
        ).execute()

    async def add_draws(self, session_id: str, part_key: str, items: list[tuple[str, int]]) -> None:
        """Record the Items (item_id, Item version) offered for a Part."""
        if not items:
            return
        rows = [
            {
                "session_id": session_id,
                "part_key": part_key,
                "item_id": item_id,
                "version": version,
                "chosen": False,
            }
            for item_id, version in items
        ]
        # Replaying a Part must not fail on Draws it already recorded.
        await (
            self._client.table("draws")
            .upsert(rows, on_conflict="session_id,part_key,item_id", ignore_duplicates=True)
            .execute()
        )

    async def choose_item(self, session_id: str, part_key: str, item_id: str) -> None:
        """Mark which offered Item the Candidate kept for a Part."""
        res = await (
            self._client.table("draws")
            .update({"chosen": True})
            .eq("session_id", session_id)
            .eq("part_key", part_key)
            .eq("item_id", item_id)
            .execute()
        )
        if not res.data:
            raise LookupError(f"no Draw for {item_id} in {part_key} of Session {session_id}")

    async def get_session(self, session_id: str) -> dict:
        """The Session's `exam_definition_ref`, `mode`, `medium` and `status`."""
        res = await (
            self._client.table("sessions")
            .select("exam_definition_ref, mode, medium, status")
            .eq("id", session_id)
            .limit(1)
            .execute()
        )
        if not res.data:
            raise LookupError(f"no Session {session_id}")
        return res.data[0]

    async def finish_session(self, session_id: str, status: SessionEnd) -> None:
        """Mark a Session `completed` or `abandoned`. A Session that already ended stays as it is."""
        await (
            self._client.table("sessions")
            .update({"status": status})
            .eq("id", session_id)
            .eq("status", "in_progress")
            .execute()
        )
