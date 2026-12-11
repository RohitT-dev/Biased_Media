#!/usr/bin/env bash
# Runs API (:8000), worker, web (:3000) and admin (:3001) together. Ctrl+C stops all.
# Starts local Supabase first if it isn't running (it keeps running after Ctrl+C; `pnpm db:stop` stops it).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# SUPABASE_HOST set in .env = the database runs on another PC; don't start one here.
REMOTE_DB="$(grep -E '^SUPABASE_HOST=' "$ROOT/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"' || true)"
if [ -n "$REMOTE_DB" ]; then
  echo "Using the database on $REMOTE_DB (SUPABASE_HOST in .env)."
elif command -v supabase >/dev/null && ! (cd "$ROOT" && supabase status >/dev/null 2>&1); then
  echo "Starting local Supabase…"
  (cd "$ROOT" && supabase start)
fi

trap 'kill 0' EXIT INT TERM

(cd "$ROOT/services" && uv run uvicorn nazariya_api.main:app --reload 2>&1 | sed 's/^/[api] /') &
(cd "$ROOT/services" && uv run procrastinate --app=nazariya_worker.app.app worker 2>&1 | sed 's/^/[worker] /') &
(cd "$ROOT" && pnpm dev) &

wait
