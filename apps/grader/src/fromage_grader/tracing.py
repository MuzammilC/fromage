"""Langfuse tracing: each grading job is one trace named `grading`."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langfuse import propagate_attributes

from fromage_grader.jobs import GradingJob, Span, Trace


def langfuse_trace(langfuse: Any) -> Trace:
    """Build the `trace` that `run_job` takes. Flushes when the job ends, because a Modal
    container can stop right after the function returns."""

    @contextmanager
    def trace(job: GradingJob) -> Iterator[Span]:
        try:
            with (
                langfuse.start_as_current_observation(
                    name="grading",
                    as_type="span",
                    input={"job_id": job.id, "session_id": job.session_id},
                ) as span,
                propagate_attributes(session_id=job.session_id, trace_name="grading"),
            ):
                yield span
        finally:
            langfuse.flush()

    return trace
