"""The Grader on Modal (ADR-0006): a thin wrapper around the `fromage_grader` package.

Deploy from the repo root: `modal deploy apps/grader/modal_app.py` (see docs/agents/modal.md).
All the logic lives in the package and is tested there. This file only wires it to Modal, so
moving to Cloud Run later means swapping this file for a Dockerfile and a FastAPI app.
"""

from pathlib import Path

import modal

# `.parent` rather than `.parents[2]`: inside the Modal container this file is `/root/modal_app.py`,
# which has no grandparent folder to index. The paths only matter when deploying from a checkout.
REPO = Path(__file__).resolve().parent.parent.parent
PACKAGE = REPO / "apps" / "grader" / "src" / "fromage_grader"
EXAM_DEFINITION = REPO / "packages" / "exam_definition" / "src" / "fromage_exam_definition"
EXAMS = REPO / "content" / "exams"

app = modal.App("fromage-grader")

# The Judge reads the Grid from the Exam Definitions in `content/exams`, so the image carries
# them and the `fromage_exam_definition` package that parses them.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "anthropic>=2.10.0",
        "fastapi[standard]",
        "langfuse>=5.2.0",
        "pydantic>=2.7",
        "pyyaml>=6",
        "supabase>=2.34.1",
    )
    .env({"FROMAGE_CONTENT_DIR": "/root/content"})
    .add_local_dir(PACKAGE, "/root/fromage_grader", ignore=["**/__pycache__", "**/*.pyc"])
    .add_local_dir(
        EXAM_DEFINITION, "/root/fromage_exam_definition", ignore=["**/__pycache__", "**/*.pyc"]
    )
    .add_local_dir(EXAMS, "/root/content/exams")
)
secrets = [modal.Secret.from_name("fromage-grader")]


@app.function(image=image, secrets=secrets, timeout=600)
def grade(job_id: str) -> str:
    """Run one grading job. Running it again for the same job does nothing."""
    from anthropic import Anthropic
    from fromage_grader.content import load_definitions
    from fromage_grader.grading import SessionGrader
    from fromage_grader.jobs import run_job
    from fromage_grader.judge import AnthropicModel, load_prompt
    from fromage_grader.store import create_store
    from fromage_grader.tracing import langfuse_trace
    from langfuse import Langfuse

    langfuse = Langfuse()
    grader = SessionGrader(load_definitions(), AnthropicModel(Anthropic(), langfuse), load_prompt())
    return run_job(job_id, create_store(), langfuse_trace(langfuse), grader)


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
