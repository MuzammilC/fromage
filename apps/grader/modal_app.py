"""The Grader on Modal (ADR-0006): a thin wrapper around the `fromage_grader` package.

Deploy from the repo root: `modal deploy apps/grader/modal_app.py` (see docs/agents/modal.md).
All the logic lives in the package and is tested there. This file only wires it to Modal, so
moving to Cloud Run later means swapping this file for a Dockerfile and a FastAPI app.
"""

from pathlib import Path

import modal

PACKAGE = Path(__file__).parent / "src" / "fromage_grader"

app = modal.App("fromage-grader")

# Only what the job imports today. The real Judge adds `fromage_exam_definition` (for `points`)
# to this image when it lands.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("fastapi[standard]", "langfuse>=5.2.0", "supabase>=2.34.1")
    .add_local_dir(PACKAGE, "/root/fromage_grader", ignore=["**/__pycache__", "**/*.pyc"])
)
secrets = [modal.Secret.from_name("fromage-grader")]


@app.function(image=image, secrets=secrets, timeout=600)
def grade(job_id: str) -> str:
    """Run one grading job. Running it again for the same job does nothing."""
    from fromage_grader.jobs import run_job
    from fromage_grader.store import create_store
    from fromage_grader.tracing import langfuse_trace
    from langfuse import Langfuse

    return run_job(job_id, create_store(), langfuse_trace(Langfuse()))


@app.function(image=image, secrets=secrets)
@modal.asgi_app()
def webhook():
    """The Supabase database webhook: check the secret, spawn the job, return at once."""
    import os

    from fastapi import FastAPI, Header, HTTPException
    from fromage_grader.webhook import WebhookAuthError, WebhookPayloadError, job_id_from_webhook

    web = FastAPI()

    @web.post("/")
    def start(payload: dict, x_webhook_secret: str | None = Header(None)) -> dict:
        try:
            job_id = job_id_from_webhook(
                os.environ.get("GRADING_WEBHOOK_SECRET"), x_webhook_secret, payload
            )
        except WebhookAuthError:
            raise HTTPException(status_code=401, detail="unauthorized") from None
        except WebhookPayloadError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        grade.spawn(job_id)
        return {"job_id": job_id}

    return web


@app.function(image=image, secrets=secrets, schedule=modal.Period(minutes=5))
def retry_pending() -> None:
    """Start jobs the webhook missed: still `pending` after the webhook should have run."""
    from fromage_grader.jobs import respawn_pending
    from fromage_grader.store import create_store

    respawn_pending(create_store(), grade.spawn)
