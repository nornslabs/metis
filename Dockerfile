# syntax=docker/dockerfile:1

FROM python:3.12-slim AS server-builder

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

COPY server/pyproject.toml server/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project


FROM node:22-slim AS web-deps

WORKDIR /app/web

COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci


FROM node:22-slim AS web-builder

WORKDIR /app/web

ENV NEXT_TELEMETRY_DISABLED=1 \
    NODE_ENV=production

COPY --from=web-deps /app/web/node_modules ./node_modules
COPY web/ ./

ARG API_ORIGIN=http://localhost:8000
ENV API_ORIGIN=$API_ORIGIN

RUN --mount=type=cache,target=/app/web/.next/cache npx next build


FROM python:3.12-slim AS runner

RUN useradd --create-home --shell /bin/bash metis

WORKDIR /app

# Node.js runtime for Next.js standalone server
COPY --from=web-builder /usr/local/bin/node /usr/local/bin/node

# Python backend + virtual environment
COPY --from=server-builder --chown=metis:metis /app/.venv /app/.venv
COPY --chown=metis:metis server/metis/ ./metis/
COPY --chown=metis:metis server/alembic.ini ./alembic.ini
COPY --chown=metis:metis server/migrations/ ./migrations/

# Next.js standalone frontend
COPY --from=web-builder --chown=metis:metis /app/web/public ./web/public
COPY --from=web-builder --chown=metis:metis /app/web/.next/standalone ./web/
COPY --from=web-builder --chown=metis:metis /app/web/.next/static ./web/.next/static

COPY --chmod=755 docker/entrypoint.sh /app/entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME="0.0.0.0" \
    API_ORIGIN="http://localhost:8000"

USER metis

EXPOSE 3000 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=15s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/v1/health')"]

ENTRYPOINT ["/app/entrypoint.sh"]
