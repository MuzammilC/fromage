from contextlib import contextmanager

import pytest
from fromage_grader.jobs import GradingJob
from fromage_grader.tracing import langfuse_trace

JOB = GradingJob(id="j1", session_id="s1")


class FakeSpan:
    def __init__(self):
        self.updates = []

    def update(self, **fields):
        self.updates.append(fields)


class FakeLangfuse:
    def __init__(self):
        self.observations = []
        self.flushed = 0

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        span = FakeSpan()
        self.observations.append((kwargs, span))
        yield span

    def flush(self):
        self.flushed += 1


def test_each_job_is_one_langfuse_trace_named_grading():
    langfuse = FakeLangfuse()
    with langfuse_trace(langfuse)(JOB) as span:
        span.update(output={"outcome": "done"})
    [(kwargs, span)] = langfuse.observations
    assert kwargs["name"] == "grading"
    assert kwargs["input"] == {"job_id": "j1", "session_id": "s1"}
    assert span.updates == [{"output": {"outcome": "done"}}]


def test_the_trace_is_flushed_before_the_container_can_stop():
    langfuse = FakeLangfuse()
    with langfuse_trace(langfuse)(JOB):
        pass
    assert langfuse.flushed == 1


def test_the_trace_is_flushed_even_when_the_job_raises():
    langfuse = FakeLangfuse()
    with pytest.raises(RuntimeError), langfuse_trace(langfuse)(JOB):
        raise RuntimeError("x")
    assert langfuse.flushed == 1
