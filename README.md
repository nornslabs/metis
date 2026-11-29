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

## Feature Flags & Flagsmith Setup

Metis supports runtime feature flags, kill switches, JSON remote config, and multivariate A/B experiments via `FEATURE_FLAG_PROVIDER`:

- **`static`** (default): reads `FF_<KEY>` environment variables for local development and CI (see [`.env.example`](.env.example)).
- **`flagsmith`**: evaluates flags locally in-process using the Flagsmith Python SDK (polling environment updates every 1 second with analytics enabled).

### 1. Environment Configuration

In `.env` (used by both local runs and `compose.yaml` services):

```env
FEATURE_FLAG_PROVIDER=flagsmith
FLAGSMITH_ENVIRONMENT_KEY=ser.your-server-side-environment-key
# Optional: override for self-hosted Flagsmith (must be https://, or http://localhost in development)
FLAGSMITH_API_URL=https://edge.api.flagsmith.com/api/v1/
```

> **Note:** `FLAGSMITH_ENVIRONMENT_KEY` must be a **Server-side Environment Key** (starts with `ser.`), found in Flagsmith under **Environment → Settings → Keys → Server-side Environment Keys**. Client-side keys are rejected because Metis uses local evaluation.

Restart your stack (`docker compose up`) after updating `.env`.

### 2. Flagsmith Dashboard Setup

Metis evaluates flags with `workspace_id` as the identity and sends `environment` (`APP_ENV`) — plus `tier` on LLM routing and rate-limit lookups — as traits for Flagsmith Segments.

#### A. Kill Switches (Boolean Flags)

Create these flags in Flagsmith with their default state **Enabled** (`true`). Toggling any flag off immediately blocks the corresponding capability without a redeploy (all default to `true` when unset):

| Flag Name | Scope |
| --- | --- |
| `llm_enabled` | Master LLM kill switch (blocks runs and key validation) |
| `llm_openai_enabled` | OpenAI (`api.openai.com`) kill switch |
| `llm_anthropic_enabled` | Anthropic (`api.anthropic.com`) kill switch |
| `llm_google_enabled` | Google Gemini (`generativelanguage.googleapis.com`) kill switch |
| `llm_local_enabled` | Local LLM (`localhost`, `127.0.0.1`, `::1`, `host.docker.internal`) kill switch |
| `exa_enabled` | Exa web research tools |
| `sarvam_enabled` | Sarvam speech-to-text |
| `linear_enabled` | Linear MCP tools, OAuth, exports, and runtime flags endpoint |
| `notion_enabled` | Notion MCP tools |

#### B. JSON Remote Config (String/JSON Flags)

Create these flags as **Enabled** with JSON string values (all default to `{}` when unset):

| Flag Name | Example JSON Value | Purpose |
| --- | --- | --- |
| `model_routing` | `{"free": "gpt-4o-mini", "default": "gpt-4o"}` | Maps `tier`, `"default"`, or `"fallback"` keys to model IDs |
| `rate_limits` | `{"free": {"requests_per_minute": 5}, "default": {"requests_per_minute": 0}}` | Per-tier RPM limit (`0` = unlimited) |
| `capabilities` | `{"voice_input": true}` | Workspace capabilities JSON object returned by the settings API |
| `run_budget_usd` | `{"value": 1.5}` | Overrides workspace `run_budget_usd` |
| `max_steps` | `{"value": 25}` | Overrides workspace `max_steps` |

#### C. Multivariate Model-Routing Experiment

To run A/B/n experiments across model-routing strategies:

1. Create an **Enabled** multivariate flag named `model_routing_strategy` with three variations (e.g., 33% / 33% / 34% split):
   - `cost_optimized`
   - `quality_optimized`
   - `balanced`
2. Create three **Enabled** JSON config flags (shaped like `model_routing`):
   - `model_routing_cost_optimized`
   - `model_routing_quality_optimized`
   - `model_routing_balanced`

Metis evaluates `model_routing_strategy` once per run (recording exposure via Flagsmith's built-in analytics) and logs `run_completed_successfully` locally when a run succeeds (note: the Flagsmith Python server SDK does not have a custom event API).

To simulate 120+ runs against your Flagsmith environment:

```bash
cd server
FEATURE_FLAG_PROVIDER=flagsmith FLAGSMITH_ENVIRONMENT_KEY=ser.xxx \
    uv run python scripts/simulate_experiment.py --provider flagsmith --runs 120
```
