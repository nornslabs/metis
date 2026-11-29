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

## Feature Flags

Metis supports runtime feature flags and kill switches via `FEATURE_FLAG_PROVIDER`:

- **`static`** (default): reads `FF_<KEY>` environment variables for local development and CI.
- **`flagsmith`**: evaluates flags locally from Flagsmith using a server-side `ser.` key (`FLAGSMITH_ENVIRONMENT_KEY`).

See [`.env.example`](.env.example) for all available `FF_*` kill switches (`FF_LLM_ENABLED`, provider switches, `FF_EXA_ENABLED`, `FF_LINEAR_ENABLED`, `FF_NOTION_ENABLED`, etc.) and remote config keys.
