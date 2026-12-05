# Fromage agent

A LiveKit Agents worker that runs a text Mock in a Session room (`session-<sessionId>`, ADR-0003).
It loads the Exam Definition the Session refers to and its `reviewed` Items from `content/`,
feeds the exam engine (`packages/exam_engine`) the Candidate's messages and the clock, and carries
out what the engine asks for: fixed French lines, Examiner replies (Claude Haiku), Relance, Draws.
It saves every turn with its Part and kind, saves the Draws and the Candidate's choices, adds the
LLM cost to the Session, and marks the Session `completed` at the end (`abandoned` if the Candidate
leaves first; resuming is not supported). Langfuse gets one trace per Session (`mock`), with a
generation for each Examiner call.

## Room protocol

| Topic  | Direction | Payload                                                           |
| ------ | --------- | ----------------------------------------------------------------- |
| `chat` | both      | Plain text: one Candidate turn, or one Examiner line, per stream  |
| `mock` | both      | JSON `RoomMessage`, defined in `schema/room-protocol.schema.json` |

The agent sends `state` (phase, Part, start and deadline as server timestamps in ms, Draw cards,
the Candidate's choices) after every change, and `examiner_typing`. The browser sends `choose_item`,
`ready`, `typing` and `done`. Nothing on either topic carries Examiner-only Data. Change the
protocol in the JSON Schema, then run `pnpm codegen`: it writes the Pydantic models
(`protocol_generated.py`) and the zod schema (`apps/web/lib/room-protocol/generated.ts`).

## Layout

`mock.py` is the runner: it holds the logic and takes the room, Examiner, store and clock as
arguments, so a whole Mock is tested with fakes (`tests/test_mock_runner.py`). `examiner.py` is the
Mock Examiner adapter on `claude-haiku-5-5` (prompt in `prompts/examiner.v1.md`, cached prefix,
per-Part block). `content.py` loads `content/`. `store.py` is the Supabase adapter and `worker.py`
the LiveKit wiring.

Check the Examiner's prompt cache against the real API with `scripts/check_examiner_cache.py`
(reads `.env.local` and `.env.secrets`): the second call must report `read > 0`.

After any change to the Examiner's prompt or adapter, run the Examiner eval (`pnpm eval:examiner`,
see `evals/README.md`) and put its report in the PR.

## Environment

Copy `.env.example` to `.env.local` in this directory (it is gitignored) and fill it in.

| Variable                                                          | Notes                                                                           |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`            | Cloud project, or the local dev server values below                             |
| `ANTHROPIC_API_KEY`                                               |                                                                                 |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` |                                                                                 |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`                       | Service role bypasses RLS: keep it server-side. Locally, from `supabase status` |
| `FROMAGE_CONTENT_DIR`                                             | Optional. Where `exams/` and `items/` are. Defaults to `content/` in the repo   |

On LiveKit Cloud the `LIVEKIT_*` values are injected for you; the others are secrets (below).

## Run locally (no cloud minutes)

Needs [uv](https://docs.astral.sh/uv/), the [LiveKit server](https://docs.livekit.io/home/self-hosting/local/)
and the [Supabase CLI](https://supabase.com/docs/guides/local-development) with Docker.

From the repo root:

```bash
supabase start && supabase db reset        # local database, includes migrations
livekit-server --dev                       # ws://localhost:7880, key "devkey", secret "secret"
uv sync --all-packages
```

Point both apps at the local servers: in `apps/agent/.env.local` set
`LIVEKIT_URL=ws://localhost:7880`, `LIVEKIT_API_KEY=devkey`, `LIVEKIT_API_SECRET=secret`,
`SUPABASE_URL=http://127.0.0.1:54321`, the local service role key, plus your Anthropic and Langfuse keys.
In `apps/web/.env.local` set `NEXT_PUBLIC_LIVEKIT_URL=ws://localhost:7880` and the same
`LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET`. Then:

```bash
uv run --env-file apps/agent/.env.local python -m fromage_agent.worker dev   # terminal 1
pnpm --filter web dev                                                         # terminal 2
```

Sign up and start a Session. The agent joins when you do and opens the Mock: the Draws and Prep
Time, then the three Parts. Until the web app has a Mock screen, type in the chat box to answer, and
watch the `mock` messages and the saved rows (`transcript_turns` with `part_key` and `kind`,
`draws`, and `sessions.status`). The Langfuse trace is named `mock`.

## Deploy to LiveKit Cloud

Install the [`lk` CLI](https://docs.livekit.io/home/cli/) and `lk cloud auth`, then **from the repo
root**. The image needs `packages/exam_engine`, `packages/exam_definition` and `content/`, so the
`Dockerfile`, `.dockerignore` and `livekit.toml` live at the root and the build context is the whole
repo (`.dockerignore` lists what goes in):

```bash
lk agent create          # first time only: writes livekit.toml
lk agent update-secrets --secrets-file apps/agent/.env.secrets   # restarts the agent; `lk agent secrets` lists them
lk agent deploy          # later deploys
```

`requirements.txt` pins the image's dependencies from `uv.lock`. After changing dependencies, regenerate it before deploying (from the repo root):

```bash
uv export --frozen --no-dev --no-emit-workspace --package fromage-agent -o apps/agent/requirements.txt
```

The workspace packages are installed from source in the `Dockerfile`, so a change in
`packages/exam_engine` or `packages/exam_definition` needs a new deploy.

`.env.secrets` holds `KEY=VALUE` lines for the variables in the table above, except `LIVEKIT_*`. It is gitignored (`.env*`).

The agent has no `agent_name`, so LiveKit dispatches it automatically to every new room.

## Tests

```bash
uv run pytest apps/agent
```
