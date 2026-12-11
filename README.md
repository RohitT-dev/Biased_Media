# Nazariya

*Same news. Different nazariya.* (working name)

Every district and constituency's record, plus how the news about it is covered: stance toward each party, persuasion
techniques, and fact-checked claims. Uttar Pradesh first, then all states. Nothing AI-generated is published until an
editor approves it.

## What's in this repo

```
apps/
  web/            Next.js public site + installable PWA (map, constituency pages, story coverage)
  admin/          Next.js editorial panel (review queue, stories, models & routing, pipeline health)
packages/
  api-client/     typed API client + TanStack Query hooks (shared by web, admin, future native app)
  core/           formatters (lakh/crore, IST), verdicts, stance labels, propaganda taxonomy
  map-config/     Mapbox layer specs, colour ramps, legends, India worldview filter
  tokens/         design tokens (neutral data colours — never party colours)
  i18n/           English + Hindi strings
  config/         shared tsconfig
services/         Python backend (one package, three modules)
  nazariya_core/    settings, DB, SSRF-safe fetcher, smart LLM router, schemas, prompts
  nazariya_api/     FastAPI: /v1/public (cached, reviewed content only) + /v1/admin (JWT + roles)
  nazariya_worker/  Procrastinate tasks: discover → fetch → dedupe → triage → embed/cluster → analyse + summarise
supabase/         SQL migrations (source of truth) + seed data
infra/            docker-compose for the LAN box, tile build script, tiles-worker/ (Cloudflare Worker serving PMTiles from R2),
                  ci/github-ci.yml (move to .github/workflows/ci.yml)
```

## Setup

### 0. Prerequisites

Node 22+, pnpm 10, Python 3.12+, [uv](https://docs.astral.sh/uv/), [Supabase CLI](https://supabase.com/docs/guides/local-development),
Docker (for local Supabase and the LAN box). Accounts/keys: Mapbox token, OpenRouter key (+ the one-time
$10 credit), Gemini API key (AI Studio), Ollama Cloud key, optionally an Anthropic API key (Claude, paid). No
Supabase cloud account is needed: the database and auth run locally.

```bash
cp .env.example .env     # fill in keys; never commit .env
```

### 1. Database

Local Supabase (config in `supabase/config.toml`). `pnpm bootstrap` does all of this and copies the URLs/keys
into `.env`; by hand:

```bash
supabase start               # Postgres (PostGIS + pgvector) :54322, API :54321, Studio :54323, Mailpit :54324
supabase migration up --local  # apply new migrations, keeps data
supabase db reset            # wipe + rebuild from migrations + seed.sql
supabase status -o env       # URLs and keys (DB_URL, API_URL, ANON_KEY, JWT_SECRET, SERVICE_ROLE_KEY)
```

Moving to hosted Supabase later: `supabase link --project-ref <ref>`, `supabase db push`, run `supabase/seed.sql`
once with `psql`, and put the project's URLs/keys in `.env` (direct connection on port 5432, not the pooler).

### 2. Backend

```bash
cd services
uv sync --extra dev
uv run pytest                                                   # unit tests (no DB/network needed)
uv run procrastinate --app=nazariya_worker.app.app schema --apply   # job-queue tables, once
uv run uvicorn nazariya_api.main:app --reload                   # API on :8000 (docs at /docs)
uv run procrastinate --app=nazariya_worker.app.app worker       # all queues, for local dev
uv run nazariya feeds-check                                     # verify seeded RSS feeds
uv run nazariya poll-now                                        # start ingesting
uv run nazariya llm-ping                                        # check Ollama / Ollama Cloud / OpenRouter / Gemini / Claude
```

On the Ollama machine(s): `ollama pull bge-m3 && ollama pull qwen3:4b`. Set their LAN addresses in `OLLAMA_NODES`.

### 3. Boundaries + map tiles

Download district and assembly-constituency GeoJSON (e.g. [DataMeet maps](https://github.com/datameet/maps)), then:

```bash
uv run nazariya geo-load districts.geojson --level district --code-prop <code field> --name-prop <name field> \
    --state-prop <state field> --state-value "Uttar Pradesh"
uv run nazariya geo-load acs.geojson --level ac --code-prop AC_NO --name-prop AC_NAME \
    --state-prop ST_NAME --state-value "Uttar Pradesh"
infra/tiles/build.sh UP     # tippecanoe → PMTiles → Cloudflare R2
```

**Tile server (one-time):**

```bash
cd infra/tiles-worker
npx wrangler login
npx wrangler r2 bucket create nazariya-tiles
# edit wrangler.toml → ALLOWED_ORIGINS (your site + admin domains)
pnpm deploy                      # prints the Worker URL → set NEXT_PUBLIC_TILES_BASE_URL
```

`build.sh` uploads a versioned archive and updates `aliases.json` in the bucket, so new tiles go live within about
a minute with no redeploy. To include rural roads, first run
`uv run nazariya load pmgsy <file> --export-roads infra/tiles/out/roads.geojson`.

### 4. Stats loaders (crime, water, roads, jobs)

Sources change URLs and column names between releases. The loaders detect columns and match district names,
including renames, NCRB police commissionerates and spelling variants. They list anything they couldn't match on
the admin **Pipeline health** page. Fix those with `nazariya geo-alias "<name in file>" --district "<our name>"`.

| Loader | Command | Source |
| --- | --- | --- |
| NCRB crime | `uv run nazariya load ncrb --resource-id <id>` or `--file crime.csv` (`--kind women` for crimes against women) | District-wise tables on data.gov.in (needs `DATA_GOV_IN_API_KEY`) or NCRB downloads |
| Jal Jeevan Mission | `uv run nazariya load jjm <csv/json path or URL>` | Export of the JJM district dashboard |
| PMGSY roads | `uv run nazariya load pmgsy <csv/geojson> [--export-roads infra/tiles/out/roads.geojson]` | PMGSY GeoSadak open data |
| MoSPI PLFS | `uv run nazariya load mospi` (`--dump` shows filter metadata) | `esankhyiki` client, no key |
| All configured | `uv run nazariya load all` | Runs monthly on the worker too |

Set `NCRB_IPC_RESOURCE_ID`, `NCRB_WOMEN_RESOURCE_ID`, `JJM_SOURCE_URL` and `PMGSY_SOURCE_URL` in `.env` to enable the
monthly refresh. Crime *rates* need district populations in `geo_units.population`; counts load either way.

### 5. Fact-check agent

```bash
uv run nazariya setup-agents                      # once: LangGraph checkpoint tables
pdftotext -layout constitution.pdf constitution.txt
uv run nazariya legal-load constitution.txt --title "Constitution of India" --kind constitution \
    --source-url https://legislative.gov.in/constitution-of-india/
uv run nazariya legal-load bns.txt --title "Bharatiya Nyaya Sanhita, 2023" --kind act --year 2023
```

The agent runs automatically on the most check-worthy claims (daily cap `FACTCHECK_DAILY_CAP`), or from the review
screen with **Run fact-check**. It checks, in order:

1. Existing fact-checks (Google Fact Check Tools API + a local cache).
2. Depending on the claim type, one of: our statistics tables, the Constitution and Acts, or how other outlets and PIB
   reported it.
3. A judge model. It must cite the numbered evidence; with no valid citations the verdict is forced to *Unverifiable*.

The run then **pauses for an editor**. Accept, override or reject it in the admin, and the run resumes and publishes.
Editor overrides feed the judge model's quality score used by the smart router.

### 6. Offline + push alerts

```bash
uv run nazariya vapid-keys        # add VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY to .env
```

Production builds register `/sw.js`. It keeps recently opened pages, API responses and map tiles available offline,
and falls back to `/offline`. Constituency and district pages have a **Get alerts** button. When an editor publishes
a story tagged to that area, subscribers get at most one notification a day. On iPhone, the site must first be added
to the Home Screen. Subscriptions are anonymous (no account), and the server only sends to known browser push
services.

### 7. Frontend

```bash
pnpm install
pnpm dev                 # web on :3000, admin on :3001
pnpm test && pnpm typecheck
pnpm gen:api             # with the API running: regenerate TS types from OpenAPI
```

### 8. First editor account

```bash
cd services && uv run nazariya grant-role you@example.org owner   # creates the auth user if needed
```

Sign in to the admin with an email code; locally the code arrives in Mailpit (http://127.0.0.1:54324).

Turn on MFA for staff accounts.

### 9. LAN box (GTX 1050, runs 24×7)

```bash
cd infra && docker compose --env-file ../.env up -d
```

Runs the API, workers and Ollama; only `cloudflared` is reachable from outside (outbound tunnel, no open ports).
The containers reach the box's local Supabase through `host.docker.internal` (run `supabase start` on the box first).
Firewall port 11434 to the LAN only.

## How the smart router works

Every model call goes through `nazariya_core.llm.router.LLMRouter`:

1. **Eligible routes** for the stage: node healthy, quota left today, input fits the context window, privacy rule
   (admin/internal text → local Ollama or Ollama Cloud only), paid cap (default $0), routing mode.
2. **Scored** on quality for that stage (learned from editor corrections), latency and quota pressure. Hard or contentious
   items weight quality up; easy ones prefer local/fast models.
3. **Tried in order.** Output is validated against a Pydantic schema, with one repair retry, then the next route.
   Low-confidence results escalate to the best-quality unused route.
4. **Logged** to `llm_calls` with a `routing_reason`, and cached by content hash.

In the admin under **Models & routing**: switch modes (Quality / Balanced / Save quota / Local only), set the daily
paid cap, pin or disable routes, and add any OpenRouter or Claude model.

**Claude.** Nodes of kind `anthropic` use the native Messages API (`nazariya_core/llm/anthropic.py`), with JSON-schema
structured output and a prompt-only fallback. The API returns no cost, so each Claude route stores its per-token
prices in `params` (`price_in_per_mtok`, `price_out_per_mtok`) and the router computes the spend that counts
against the paid cap. Seeded routes: Sonnet for `analyse` and `factcheck_judge`, Opus for `analyse` escalations.
They stay idle until you set `ANTHROPIC_API_KEY` and raise the cap (in `.env` and the admin; the lower wins).
Claude has no embeddings API, so `embed` stays on Ollama, and the node is not allowed internal/admin text unless you
set `privacy_ok` on it. From the review screen, use **Re-run with…** or
**Compare top 3 models**.

## Status

| Area | State |
| --- | --- |
| Schema, seed, RLS, audit log | Done (tested on Postgres 16 with PostGIS/pgvector stubbed) |
| Ingestion: RSS/Google News/PIB → fetch → extract → dedupe → geotag | Done |
| Smart LLM router + triage/analyse/summarise stages | Done (selector unit-tested) |
| Public + admin API | Done |
| Web: home, UP map, district/AC pages, story coverage, methodology | Done |
| Admin: review queue, review screen, stories, models & routing, pipeline health | Done |
| Fact-check agent (LangGraph: fact-checks → stats / legal / coverage → judge → editor review) | Done |
| Stats loaders: NCRB crime, JJM water, PMGSY roads, MoSPI PLFS jobs + national benchmarks | Done |
| Google News link decoding (legacy + current format) | Done |
| Offline service worker + Web Push alerts | Done |
| Tile server (Cloudflare Worker + R2, versioned aliases) | Done — needs your Cloudflare login to deploy |
| Claude (Anthropic API) as a router node + admin picker | Done (transport unit-tested) |
| Local Supabase (CLI + Docker) as the default database/auth | Done |
| ECI results + affidavit loader (representatives on scorecards) | Next |
| CI deploy jobs | Next |

## Rules this codebase enforces

- Public endpoints read only **approved** analyses and **published** stories.
- Full article text stays private; the public site shows headlines, short excerpts and links.
- Propaganda spans and stance evidence must be exact quotes found in the article. Anything else is dropped.
- The scraper refuses private/LAN addresses (SSRF guard) and respects robots.txt.
- Fact-check verdicts must cite retrieved evidence; the agent never publishes. An editor always decides.
- Push is sent only to known browser push services, at most one alert a day per subscriber.
- Same rubric for every party; party colours are never used to encode scores.
