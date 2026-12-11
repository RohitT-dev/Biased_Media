#!/usr/bin/env bash
# One-shot setup: env file, dependencies, local Supabase (Docker), schema + seed, job-queue + agent tables.
# Safe to re-run: every step skips itself when already done, and new migrations are applied on each run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

step() { printf '\n\033[1m→ %s\033[0m\n' "$*"; }
need() { command -v "$1" >/dev/null || { echo "Missing: $1 ($2)"; exit 1; }; }
# In-place sed that works with both BSD (macOS) and GNU sed.
sedi() { if sed --version >/dev/null 2>&1; then sed -i "$@"; else sed -i '' "$@"; fi; }
# Set KEY=VALUE in .env (replace the line, or append it).
set_env() {
  if grep -qE "^$1=" .env; then sedi "s|^$1=.*|$1=$2|" .env; else printf '%s=%s\n' "$1" "$2" >> .env; fi
}

need pnpm "npm i -g pnpm"
need uv "brew install uv"
need psql "brew install libpq && brew link --force libpq"
need supabase "brew install supabase/tap/supabase"

step ".env"
if [ ! -f .env ]; then
  cp .env.example .env
  set_env REVALIDATE_SECRET "$(openssl rand -hex 24)"
  echo "Created .env from .env.example."
fi
# Next.js only reads env files from its own app folder.
ln -sf ../../.env apps/web/.env.local
ln -sf ../../.env apps/admin/.env.local

step "Dependencies"
pnpm install
(cd services && uv sync --extra dev)

# SUPABASE_HOST in .env = the database runs on another PC (see scripts/db-host.sh); empty = on this machine.
REMOTE_DB="$(grep -E '^SUPABASE_HOST=' .env | head -1 | cut -d= -f2- | tr -d '"' || true)"

if [ -n "$REMOTE_DB" ]; then
  step "Database on $REMOTE_DB (SUPABASE_HOST)"
  DATABASE_URL="$(grep -E '^DATABASE_URL=' .env | head -1 | cut -d= -f2- | tr -d '"')"
  psql "$DATABASE_URL" -tAc "select 1" >/dev/null || {
    echo "Can't reach the database at $REMOTE_DB. Start it there (scripts/db-host.sh), or run: bash scripts/use-remote-db.sh local"
    exit 1; }
  supabase migration up --db-url "$DATABASE_URL"
else
  step "Local Supabase"
  need docker "install Docker Desktop (or OrbStack) and start it — or host the database on another PC: see SETUP.md"
  docker info >/dev/null 2>&1 || { echo "Docker isn't running — start Docker Desktop, then re-run."; exit 1; }
  if supabase status >/dev/null 2>&1; then
    echo "Already running."
  else
    supabase start   # first run pulls images (a few minutes); a fresh DB gets migrations + seed.sql
  fi
  # Apply migrations added since the DB was created (no-op when up to date; never wipes data).
  supabase migration up --local

  step ".env ← local Supabase URLs and keys"
  STATUS="$(supabase status -o env)"
  val() { printf '%s\n' "$STATUS" | grep -E "^$1=" | head -1 | cut -d= -f2- | tr -d '"'; }
  set_env DATABASE_URL "$(val DB_URL)"
  set_env SUPABASE_URL "$(val API_URL)"
  set_env NEXT_PUBLIC_SUPABASE_URL "$(val API_URL)"
  set_env SUPABASE_JWT_SECRET "$(val JWT_SECRET)"
  set_env NEXT_PUBLIC_SUPABASE_ANON_KEY "$(val ANON_KEY)"
  set_env SUPABASE_SERVICE_ROLE_KEY "$(val SERVICE_ROLE_KEY)"
  echo "  DATABASE_URL=$(val DB_URL)"
  echo "  SUPABASE_URL=$(val API_URL)"
  DATABASE_URL="$(val DB_URL)"
fi
export DATABASE_URL

step "Job queue + fact-check agent tables"
cd services
if [ "$(psql "$DATABASE_URL" -tAc "select to_regclass('public.procrastinate_jobs') is not null")" = "t" ]; then
  echo "Job queue already set up."
else
  uv run procrastinate --app=nazariya_worker.app.app schema --apply
fi
uv run nazariya setup-agents

step "Done"
cat <<'EOF'
Start everything with:  pnpm dev:all
Make yourself an editor: (cd services && uv run nazariya grant-role you@example.org owner)
EOF
H="${REMOTE_DB:-127.0.0.1}"
echo "Supabase Studio:         http://$H:54323    Login codes (Mailpit): http://$H:54324"
