# Quick setup

The database and login are a **local Supabase** in Docker (no Supabase cloud account needed). It can run on this
machine, or on another PC in your network that has Docker; see [Database on another PC](#database-on-another-pc).

You need: Node 22+, pnpm, `uv`, `psql`, Docker Desktop (or OrbStack) running, and the Supabase CLI:

```bash
brew install supabase/tap/supabase libpq uv && brew link --force libpq
```

## 1. Add at least one AI key to `.env`
Any one works: `GEMINI_API_KEY` (free, aistudio.google.com) is the easiest. Others: `OPENROUTER_API_KEY`,
`OLLAMA_CLOUD_API_KEY`, `ANTHROPIC_API_KEY` (Claude — paid, see below).

## 2. Run
```bash
pnpm bootstrap
```
```bash
pnpm dev:all
```
Site → http://localhost:3000 · Admin → http://localhost:3001 · API docs → http://localhost:8000/docs
Supabase Studio → http://127.0.0.1:54323 · Login codes (Mailpit) → http://127.0.0.1:54324

`pnpm bootstrap` is safe to re-run. It installs everything, starts local Supabase (first run downloads the
images), applies new migrations, writes the local database URL and keys into `.env`, and links `.env` into both
Next apps.

## 3. Make yourself an editor
```bash
cd services && uv run nazariya grant-role you@example.org owner
```
Then open the admin, enter that email, and read the 6-digit code in Mailpit (nothing is really emailed locally).

## Database commands
| Command | What it does |
| --- | --- |
| `pnpm db:start` / `pnpm db:stop` | Start / stop local Supabase (data is kept between restarts) |
| `pnpm db:migrate` | Apply new files in `supabase/migrations` without touching data |
| `pnpm db:reset` | **Wipe** the local database and rebuild it from migrations + `seed.sql` |
| `pnpm db:status` | Show local URLs and keys |

## Database on another PC
Use this when the dev machine has no Docker, or to keep the data on a bigger box. The data lives in that PC's
Docker volumes; the API, worker, site and admin keep running on the dev machine.

**On the PC with Docker** (needs Docker Desktop, the Supabase CLI and a copy of this repo, at least `supabase/`
and `scripts/`):

```bash
bash scripts/db-host.sh
```
On **Windows** nothing needs installing first. Copy the repo folder over, open PowerShell in it and run:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\db-host.ps1 -WithOllama -PullModels
```
It asks for admin rights, then installs what's missing: WSL 2, Docker Desktop (via winget), the Supabase CLI
(and with `-WithOllama`, Ollama listening on the LAN; `-PullModels` also pulls `qwen3:4b` and `bge-m3`). The first
time it installs WSL / Docker it asks you to **restart Windows and run it again**. On Docker Desktop's first start,
accept its terms in the Docker window (sign-in is optional). It sets Docker to start on login, opens the ports to
the local network only, and logs to `.logs\db-host.log`. Leave out `-WithOllama -PullModels` if that PC only
hosts the database; add `-Ip 192.168.1.50` if it guesses the wrong address. The firewall rules apply on
**Private** networks only (set your home network to Private). Add `-AllowFrom <dev machine IP>` so only your dev
machine can connect: the local database uses the Supabase CLI's well-known default password and keys.

It starts Supabase, applies the migrations + seed, and writes `.logs/db-remote.env` with the PC's LAN address.
Ports 54321 (API/Auth), 54322 (Postgres), 54323 (Studio) and 54324 (Mailpit) must be reachable from your LAN,
**never from the internet** (the database password is the CLI default `postgres`).

**On the dev machine**, with that file copied over:

```bash
bash scripts/use-remote-db.sh 192.168.1.50 path/to/db-remote.env
```
This sets `SUPABASE_HOST`, the URLs and keys in `.env`, checks the connection, applies new migrations and sets up
the job queue. From then on `pnpm bootstrap` / `pnpm dev:all` skip Docker on this machine. New migrations:
`supabase migration up --db-url "$DATABASE_URL"` (or re-run `pnpm bootstrap`). Back to a local database:
`bash scripts/use-remote-db.sh local`, then `pnpm bootstrap`. Give the PC a fixed IP (DHCP reservation in your
router) so the address doesn't change.

## Ollama on another PC
Run models on a PC with a GPU and use them from the admin.

1. On that PC, make Ollama listen on the network: set the environment variable `OLLAMA_HOST=0.0.0.0` and restart
   Ollama (Windows: System → Environment variables, then quit/reopen Ollama from the tray; Linux:
   `sudo systemctl edit ollama` → `Environment="OLLAMA_HOST=0.0.0.0"`). Allow TCP 11434 from your LAN only.
   Pull models: `ollama pull qwen3:4b && ollama pull bge-m3`.
2. Admin → **Models & routing** → **Ollama on other PCs**: give it a name (e.g. `gpu-pc`) and its address
   (its **IP address**, e.g. `192.168.1.50`; names are refused), **Test connection** (lists the installed models), **Save PC**.
3. **Add a model from an Ollama PC**: pick the PC, click a model, choose the stage and priority, **Add**.
   The workers use it within ~30 s; the node's health shows in the Nodes table, where it can be switched off.

`OLLAMA_NODES` in `.env` still works as a per-machine override and wins over the address saved in the admin.

## Claude (Anthropic API)
Set `ANTHROPIC_API_KEY`. Claude routes (Sonnet for analysis + fact-check judging, Opus for escalations) are already
in the database but are paid, so they only run while today's paid spend is under the cap. To turn them on, raise
`LLM_PAID_CAP_USD` in `.env` **and** the daily paid cap in admin → Models & routing (the lower value wins).
Add more Claude models from the same page. Check it works with `cd services && uv run nazariya llm-ping`.

## Optional extras
Map (`NEXT_PUBLIC_MAPBOX_TOKEN`), push alerts (`uv run nazariya vapid-keys`), stats loaders, fact-check sources, tiles. All covered in `README.md`.
