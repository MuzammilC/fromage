"""The Supabase database webhook that starts a grading job."""

import hmac
from typing import Any


class WebhookAuthError(Exception):
    """The request did not carry the shared secret."""


class WebhookPayloadError(ValueError):
    """The request is not a new `grading_jobs` row."""


def job_id_from_webhook(secret: str | None, sent_secret: str | None, payload: Any) -> str:
    """Check the shared secret, then return the id of the job the webhook announces."""
    if not secret or not sent_secret or not hmac.compare_digest(secret, sent_secret):
        raise WebhookAuthError("missing or wrong webhook secret")
    if not isinstance(payload, dict) or payload.get("type") != "INSERT":
        raise WebhookPayloadError("not an INSERT event")
    if payload.get("table") != "grading_jobs":
        raise WebhookPayloadError("not a grading_jobs event")
    record = payload.get("record")
    job_id = record.get("id") if isinstance(record, dict) else None
    if not isinstance(job_id, str) or not job_id:
        raise WebhookPayloadError("event has no job id")
    return job_id
