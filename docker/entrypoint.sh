#!/usr/bin/env bash
set -euo pipefail

pids=()

cleanup() {
  local code=$?
  trap - SIGTERM SIGINT
  for pid in "${pids[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done
  wait || true
  exit "$code"
}

trap cleanup SIGTERM SIGINT

if [[ "${SKIP_MIGRATIONS:-false}" != "true" ]]; then
  echo "[entrypoint] Running database migrations..."
  if [[ -n "${MIGRATE_DATABASE_URL:-}" ]]; then
    DATABASE_URL="$MIGRATE_DATABASE_URL" alembic upgrade head
  else
    alembic upgrade head
  fi
fi

echo "[entrypoint] Starting API server..."
uvicorn metis.entrypoints.api:app --host 0.0.0.0 --port 8000 &
pids+=($!)

echo "[entrypoint] Starting agent worker..."
arq metis.entrypoints.worker.AgentWorkerSettings &
pids+=($!)

echo "[entrypoint] Starting maintenance worker..."
arq metis.entrypoints.worker.MaintenanceWorkerSettings &
pids+=($!)

echo "[entrypoint] Starting scheduler..."
python -m metis.entrypoints.scheduler &
pids+=($!)

echo "[entrypoint] Starting web server..."
PORT="${PORT:-3000}" HOSTNAME="0.0.0.0" node /app/web/server.js &
pids+=($!)

# Wait for any process to exit; if one crashes, tear down the rest so Docker restarts cleanly.
wait -n "${pids[@]}"
exit_code=$?
echo "[entrypoint] A process exited with code ${exit_code}, shutting down..."
exit "$exit_code"
