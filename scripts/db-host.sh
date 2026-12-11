#!/usr/bin/env bash
# Run this ON THE PC THAT HAS DOCKER (Linux, macOS, or Windows via WSL / Git Bash) to host the database there.
# It needs a copy of this repo's supabase/ folder (git clone the repo, or copy the folder).
#   bash scripts/db-host.sh            # start (or reuse) local Supabase, apply new migrations, print the .env lines
#   bash scripts/db-host.sh 192.168.1.50   # same, but use this LAN address in the printed lines
# Then on the dev machine:  bash scripts/use-remote-db.sh <this PC's IP> .logs/db-remote.env
# The data lives in this PC's Docker volumes (supabase_db_nazariya). `supabase stop` keeps it; `supabase stop --no-backup` deletes it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

command -v supabase >/dev/null || { echo "Install the Supabase CLI: https://supabase.com/docs/guides/local-development/cli/getting-started"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker isn't running — start Docker Desktop, then re-run."; exit 1; }

if supabase status >/dev/null 2>&1; then
  echo "Supabase is already running."
else
  supabase start   # first run pulls images (a few minutes); a fresh DB gets migrations + seed.sql
fi
supabase migration up --local

IP="${1:-}"
if [ -z "$IP" ]; then
  # Best guess at this PC's LAN address.
  IP="$( (ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}') \
     || (ipconfig getifaddr en0 2>/dev/null) || true)"
  IP="$(printf '%s' "$IP" | head -1)"
  [ -n "$IP" ] || IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
fi
[ -n "$IP" ] || { echo "Couldn't detect this PC's LAN IP; re-run with it: bash scripts/db-host.sh 192.168.1.50"; exit 1; }

mkdir -p .logs
supabase status -o env | sed -e "s/127\.0\.0\.1/$IP/g" -e "s/localhost/$IP/g" > .logs/db-remote.env
echo
echo "Database host ready at $IP. Lines for the dev machine's .env are in .logs/db-remote.env:"
grep -E '^(API_URL|DB_URL|STUDIO_URL|INBUCKET_URL|MAILPIT_URL)=' .logs/db-remote.env || true
cat <<MSG

Open these ports to your LAN only (not the internet) in this PC's firewall:
  54321 (API + Auth), 54322 (Postgres), 54323 (Studio), 54324 (Mailpit: admin login codes)
Copy .logs/db-remote.env to the dev machine and run there:
  bash scripts/use-remote-db.sh $IP path/to/db-remote.env
MSG
