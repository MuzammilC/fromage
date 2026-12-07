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
