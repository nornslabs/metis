# Metis
Metis is an agentic planning application that turns a raw idea into a researched, scored, and buildable plan—conducting an adaptive interview, researching competitors and market facts, scoring against a fixed rubric, and generating a spec, HLD, and Linear-ready phases and tasks.

## Structure

- `server/`: Python backend using FastAPI, LangGraph, and Arq.
- `web/`: Next.js frontend with Tailwind CSS and shadcn/ui.

## Prerequisites

- [Docker](https://www.docker.com/) and Docker Compose (recommended—no local Python, Node.js, Postgres, or Redis setup required).
- [uv](https://docs.astral.sh/uv/) (optional, only needed to run tests or scoring evals locally).

## Running with Docker (Recommended)

Use Docker Compose to run the full stack instead of setting up services locally.

1. Create your environment file and set `ENCRYPTION_MASTER_KEY` (and customize database passwords if desired):

   ```bash
   cp .env.example .env
   ```

   You can generate a key with:

   ```bash
   python -c "import secrets, base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
   ```

2. Build and start all services (Postgres with `pgvector`, Redis, database migrations, API, Arq workers, scheduler, and web app):

   ```bash
   docker compose up --build
   ```

   - Web: `http://localhost:3000`
   - API: `http://localhost:8000`

   To stop and remove volumes:

   ```bash
   docker compose down -v
   ```

## Tests & Evals

### Tests

```bash
cd server
uv run pytest
```

Database and Redis tests use `TEST_DATABASE_URL` (default `postgresql+asyncpg://postgres:postgres@localhost:5432/metis`) and `TEST_REDIS_URL` (default `redis://localhost:6379/15`), and skip when those services are unreachable. Run `uv run alembic upgrade head` against the test database first.

### Scoring Evals

Run the scoring evaluation suite against a fixed set of ideas to catch regressions when prompts or models change:

```bash
cd server
uv run python -m evals.run_scoring
```

See [`server/evals/README.md`](server/evals/README.md) for configuration, interpreting results, and adding cases.

## Feature Flags & Kill Switches

Metis reads feature flags, **kill switches**, and JSON remote config from `FF_<KEY>` environment variables via `StaticProvider` (see [`.env.example`](.env.example)). Restart your stack (`docker compose up`) after updating `.env`.

### A. Kill Switches (Boolean Flags)

All kill switches default to `true` when unset. Set `FF_<KEY>=false` to disable a capability across workspaces:

| Env Var | Scope |
| --- | --- |
| `FF_LLM_ENABLED` | Master LLM kill switch (blocks runs and key validation) |
| `FF_LLM_OPENAI_ENABLED` | OpenAI (`api.openai.com`) kill switch |
| `FF_LLM_ANTHROPIC_ENABLED` | Anthropic (`api.anthropic.com`) kill switch |
| `FF_LLM_GOOGLE_ENABLED` | Google Gemini (`generativelanguage.googleapis.com`) kill switch |
| `FF_LLM_LOCAL_ENABLED` | Local LLM (`localhost`, `127.0.0.1`, `::1`, `host.docker.internal`) kill switch |
| `FF_EXA_ENABLED` | Exa web research tools |
| `FF_SARVAM_ENABLED` | Sarvam speech-to-text |
| `FF_LINEAR_ENABLED` | Linear MCP tools, OAuth, exports, and runtime flags endpoint |
| `FF_NOTION_ENABLED` | Notion MCP tools |

### B. JSON Remote Config (String/JSON Flags)

Set `FF_<KEY>` to a JSON string to configure runtime defaults (all default to `{}` when unset):

| Env Var | Example JSON Value | Purpose |
| --- | --- | --- |
| `FF_MODEL_ROUTING` | `{"free": "gpt-4o-mini", "default": "gpt-4o"}` | Maps `tier`, `"default"`, or `"fallback"` keys to model IDs |
| `FF_RATE_LIMITS` | `{"free": {"requests_per_minute": 5}, "default": {"requests_per_minute": 0}}` | Per-tier RPM limit (`0` = unlimited) |
| `FF_CAPABILITIES` | `{"voice_input": true}` | Workspace capabilities JSON object returned by the settings API |
| `FF_RUN_BUDGET_USD` | `{"value": 1.5}` | Overrides workspace `run_budget_usd` |
| `FF_MAX_STEPS` | `{"value": 25}` | Overrides workspace `max_steps` |
