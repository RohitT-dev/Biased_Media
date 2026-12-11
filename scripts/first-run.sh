#!/usr/bin/env bash
# First run on a Mac: install missing tools (Homebrew), make sure Docker is up, set everything up, start it all.
#   bash scripts/first-run.sh
# Re-running is safe. After the first time, `pnpm dev:all` is enough.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# Everything printed here is also saved to .logs/first-run.log (handy for debugging).
mkdir -p .logs
exec > >(tee -a .logs/first-run.log) 2>&1
echo "=== $(date) ==="

say() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

say "Checking tools"
have brew || { echo "Homebrew is needed: https://brew.sh — install it, then re-run."; exit 1; }
have node || brew install node@22
have pnpm || { corepack enable 2>/dev/null && corepack prepare pnpm@10 --activate 2>/dev/null; } || brew install pnpm
have uv || brew install uv
have psql || { brew install libpq && brew link --force libpq; }
have supabase || brew install supabase/tap/supabase
for t in node pnpm uv psql supabase; do printf '  %-9s %s\n' "$t" "$(command -v $t || echo MISSING)"; done

say "Docker"
if grep -qE '^SUPABASE_HOST=.+' .env 2>/dev/null; then
  echo "  Database runs on another PC (SUPABASE_HOST in .env): Docker not needed here."
elif ! docker info >/dev/null 2>&1; then
  if [ -d /Applications/OrbStack.app ]; then open -a OrbStack
  elif [ -d /Applications/Docker.app ]; then open -a Docker
  else
    echo "No Docker here. Either install Docker Desktop / OrbStack (brew install --cask orbstack), or host the"
    echo "database on another PC that has Docker: see 'Database on another PC' in SETUP.md."
    exit 1
  fi
  printf '  waiting for Docker to start'
  for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; printf '.'; sleep 2; done; echo
  docker info >/dev/null 2>&1 || { echo "Docker didn't start. Open it manually, then re-run."; exit 1; }
  echo "  Docker is running."
else
  echo "  Docker is running."
fi

say "Setup (deps, local Supabase, schema, .env)"
bash scripts/setup.sh

say "Starting API, worker, site and admin (Ctrl+C to stop)"
exec bash scripts/dev.sh
