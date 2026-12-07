import pytest
from fromage_grader.webhook import WebhookAuthError, WebhookPayloadError, job_id_from_webhook

SECRET = "s3cret-value"
INSERT = {"type": "INSERT", "table": "grading_jobs", "schema": "public", "record": {"id": "j1"}}


def test_a_signed_insert_gives_the_job_id():
    assert job_id_from_webhook(SECRET, SECRET, INSERT) == "j1"


@pytest.mark.parametrize("sent", [None, "", "wrong", SECRET + "x", SECRET[:-1]])
def test_a_wrong_or_missing_secret_is_refused(sent):
    with pytest.raises(WebhookAuthError):
        job_id_from_webhook(SECRET, sent, INSERT)


def test_a_server_without_a_secret_refuses_everything():
    with pytest.raises(WebhookAuthError):
        job_id_from_webhook("", "", INSERT)
    with pytest.raises(WebhookAuthError):
        job_id_from_webhook(None, None, INSERT)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"type": "UPDATE", "table": "grading_jobs", "record": {"id": "j1"}},
        {"type": "INSERT", "table": "sessions", "record": {"id": "j1"}},
        {"type": "INSERT", "table": "grading_jobs"},
        {"type": "INSERT", "table": "grading_jobs", "record": {}},
        {"type": "INSERT", "table": "grading_jobs", "record": {"id": 7}},
        {"type": "INSERT", "table": "grading_jobs", "record": "j1"},
        [],
        None,
    ],
)
def test_a_payload_that_is_not_a_new_grading_job_is_refused(payload):
    with pytest.raises(WebhookPayloadError):
        job_id_from_webhook(SECRET, SECRET, payload)


def test_the_secret_is_checked_before_the_payload():
    with pytest.raises(WebhookAuthError):
        job_id_from_webhook(SECRET, "wrong", {})
