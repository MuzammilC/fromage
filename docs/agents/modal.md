# Modal (Grader)

The Grader runs on Modal (ADR-0006). The Supabase database webhook calls a Modal endpoint, which spawns the grading job.

## Setup

Install the CLI and log in once:

```bash
uv tool install modal
modal setup
```

## Secret

The Modal secret `fromage-grader` holds `ANTHROPIC_API_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` and `GRADING_WEBHOOK_SECRET`.

`GRADING_WEBHOOK_SECRET` is shared with the Supabase database webhook, which sends it so that only Supabase can start a grading job. Modal never shows a secret's values again, so keep a copy of the webhook secret somewhere safe.

## Create or rotate

From the repo root. `--force` replaces the whole secret, so afterwards update the Supabase webhook with the new `GRADING_WEBHOOK_SECRET`. The command copies it to the clipboard (macOS) without printing it.

```bash
set -a && source .env && set +a && GRADING_WEBHOOK_SECRET=$(openssl rand -hex 32) && printf %s "$GRADING_WEBHOOK_SECRET" | pbcopy && modal secret create --force fromage-grader ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" SUPABASE_URL="$SUPABASE_URL" SUPABASE_SERVICE_ROLE_KEY="$SUPABASE_SERVICE_ROLE_KEY" LANGFUSE_PUBLIC_KEY="$LANGFUSE_PUBLIC_KEY" LANGFUSE_SECRET_KEY="$LANGFUSE_SECRET_KEY" LANGFUSE_BASE_URL="$LANGFUSE_BASE_URL" GRADING_WEBHOOK_SECRET="$GRADING_WEBHOOK_SECRET"
```

`.env` must be valid shell (`KEY=value`, no spaces around `=`) to be sourced this way.

## How a Session gets graded

1. The agent completes a Session. A trigger on `sessions` inserts a `grading_jobs` row (`pending`).
2. A Supabase database webhook on that INSERT calls the Modal `webhook` endpoint. It checks the `x-webhook-secret` header against `GRADING_WEBHOOK_SECRET`, `.spawn()`s `grade` and returns at once.
3. `grade` claims the job (`pending` to `running`) and loads the Transcript. The Judge (Sonnet 5.5, prompt `prompts/judge.v<N>.md`, highest version wins) rates `lexique` in 3 samples, one structured call each. Quotes that are not verbatim in a Candidate turn are dropped, and a Judgement left with no valid quote is flagged. The Judgements and the Band Distribution go to `judgements` and `band_distributions` (each sample is written once), the Judge cost is added to the Session with `add_session_cost` (`cost_breakdown.judge`), and the job is marked `done` with a short summary in `result`, or `failed` with the error. It is one Langfuse trace named `grading`, with one `judge` generation per sample.
4. The `retry_pending` cron runs every 5 minutes and spawns `grade` for jobs still `pending` after 2 minutes, in case the webhook was missed. A job is claimed with a compare-and-set, so the webhook and the cron starting the same job still produce one result.

A job stuck in `running` (a container that died mid-run) is not retried yet. Look for old `running` rows in `grading_jobs`.

## Deploy

From the repo root, after the secret exists:

```bash
modal deploy apps/grader/modal_app.py
```

It prints the `webhook` endpoint URL. Redeploy after every change to `apps/grader/src/fromage_grader`.

## Supabase webhook (once, in the dashboard)

Database, Webhooks, Create a new hook:

- Table `grading_jobs`, event **Insert**, type **HTTP Request**, method `POST`.
- URL: the `webhook` endpoint URL that `modal deploy` prints (`https://<workspace>--fromage-grader-webhook.<region>.modal.run`). Not the "View Deployment" link to modal.com: with that URL, completing a Session fails, because the hook runs in the same transaction.
- Timeout `5000` ms. The default 1000 ms can be shorter than a cold start, and the cron covers a missed call anyway.
- HTTP headers: `Content-Type: application/json` and `x-webhook-secret: <GRADING_WEBHOOK_SECRET>`.

The webhook is not in a migration because it holds the secret and the endpoint URL.

## Check it works

Finish a Mock on production. The Session's row in `grading_jobs` goes `pending`, `running`, `done` with `result.judge = "judge-v1"`. Three `judgements` rows and one `band_distributions` row appear for `lexique`, `sessions.cost_breakdown` gains a `judge` entry, and a `grading` trace with three `judge` generations appears in Langfuse. Open `/session/<id>/report` as the Candidate: the Band shows with quotes that appear in the Transcript.

The image also carries `content/exams` and `fromage_exam_definition`, because the Judge reads the Grid from the Exam Definition. Deploying from the repo root picks them up.
