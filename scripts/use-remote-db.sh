#!/usr/bin/env bash
# Run on the DEV MACHINE (no Docker needed) to use a database hosted on another PC (see db-host.sh / db-host.ps1).
#   bash scripts/use-remote-db.sh 192.168.1.50 db-remote.env     # file = `supabase status -o env` from that PC
#   ssh me@192.168.1.50 'cd nazariya && supabase status -o env' | bash scripts/use-remote-db.sh 192.168.1.50
# Writes the URLs and keys into .env, checks the connection, applies new migrations and sets up the job queue.
# To go back to a database on this machine:  bash scripts/use-remote-db.sh local
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

sedi() { if sed --version >/dev/null 2>&1; then sed -i "$@"; else sed -i '' "$@"; fi; }
set_env() {
  if grep -qE "^$1=" .env; then sedi "s|^$1=.*|$1=$2|" .env; else printf '%s=%s\n' "$1" "$2" >> .env; fi
}

IP="${1:?usage: use-remote-db.sh <db PC IP | local> [status.env]}"
[ -f .env ] || cp .env.example .env

if [ "$IP" = "local" ]; then
  set_env SUPABASE_HOST ""
  echo "SUPABASE_HOST cleared: next 'pnpm bootstrap' starts Supabase on this machine and rewrites the URLs/keys."
  exit 0
fi

if [ -n "${2:-}" ]; then STATUS="$(cat "$2")"; else
  [ -t 0 ] && { echo "Give the status file from the DB PC (its .logs/db-remote.env), or pipe it in."; exit 1; }
  STATUS="$(cat)"
fi
# Point every local address at the DB PC (also handles raw `supabase status -o env` output).
STATUS="$(printf '%s\n' "$STATUS" | sed -e "s/127\.0\.0\.1/$IP/g" -e "s/localhost/$IP/g")"
val() { printf '%s\n' "$STATUS" | grep -E "^$1=" | head -1 | cut -d= -f2- | tr -d '"'; }

DB_URL="$(val DB_URL)"; API_URL="$(val API_URL)"
[ -n "$DB_URL" ] && [ -n "$API_URL" ] || { echo "No DB_URL / API_URL in the status input."; exit 1; }

echo "Checking $DB_URL …"
psql "$DB_URL" -tAc "select 1" >/dev/null || {
  echo "Can't reach Postgres on $IP:54322. On the DB PC: is Supabase running, and is port 54322 open to your LAN?"; exit 1; }
curl -fsS -o /dev/null "$API_URL/auth/v1/health" -H "apikey: $(val ANON_KEY)" || {
  echo "Can't reach the Supabase API on $API_URL. Open port 54321 to your LAN on the DB PC."; exit 1; }

set_env SUPABASE_HOST "$IP"
set_env DATABASE_URL "$DB_URL"
set_env SUPABASE_URL "$API_URL"
set_env NEXT_PUBLIC_SUPABASE_URL "$API_URL"
set_env SUPABASE_JWT_SECRET "$(val JWT_SECRET)"
set_env NEXT_PUBLIC_SUPABASE_ANON_KEY "$(val ANON_KEY)"
set_env SUPABASE_SERVICE_ROLE_KEY "$(val SERVICE_ROLE_KEY)"
echo "  .env now points at the database on $IP"

echo "Applying new migrations…"
supabase migration up --db-url "$DB_URL"

export DATABASE_URL="$DB_URL"
cd services
if [ "$(psql "$DATABASE_URL" -tAc "select to_regclass('public.procrastinate_jobs') is not null")" != "t" ]; then
  uv run procrastinate --app=nazariya_worker.app.app schema --apply
fi
uv run nazariya setup-agents

cat <<MSG

Done. Start the app with:  pnpm dev:all
Supabase Studio:  http://$IP:54323     Admin login codes (Mailpit):  http://$IP:54324
MSG
