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
infra/            docker-compose for the LAN box (API, workers, Ollama, cloudflared), tile build script,
                  ci/github-ci.yml (move to .github/workflows/ci.yml)
```

## Setup

### 0. Prerequisites

Node 22+, pnpm 10, Python 3.12+, [uv](https://docs.astral.sh/uv/), [Supabase CLI](https://supabase.com/docs/guides/local-development),
Docker (for local Supabase and the LAN box). Accounts/keys: Supabase (free), Mapbox token, OpenRouter key (+ the one-time
$10 credit), Gemini API key (AI Studio), Ollama Cloud key.

```bash
cp .env.example .env     # fill in keys; never commit .env
```

### 1. Database

```bash
supabase init            # once; creates supabase/config.toml, keeps existing migrations
supabase start           # local Postgres with PostGIS + pgvector on :54322
supabase db reset        # applies migrations + seed.sql
```

For the hosted project: `supabase link --project-ref <ref>`, then `supabase db push`, and run `supabase/seed.sql` once with `psql`.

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
uv run nazariya llm-ping                                        # check Ollama / Ollama Cloud / OpenRouter / Gemini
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

Serve the PMTiles from R2 with the [Protomaps Cloudflare Worker](https://docs.protomaps.com/deploy/cloudflare) and set
`NEXT_PUBLIC_TILES_BASE_URL` to the Worker URL.

### 4. Frontend

```bash
pnpm install
pnpm dev                 # web on :3000, admin on :3001
pnpm test && pnpm typecheck
pnpm gen:api             # with the API running: regenerate TS types from OpenAPI
```

### 5. First editor account

Invite yourself in Supabase → Authentication, then:

```sql
insert into user_roles (user_id, role) values ('<auth user id>', 'owner');
```

Turn on MFA for staff accounts.

### 6. LAN box (GTX 1050, runs 24×7)

```bash
cd infra && docker compose --env-file ../.env up -d
```

Runs the API, workers and Ollama; only `cloudflared` is reachable from outside (outbound tunnel, no open ports).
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

In the admin under **Models & routing**: switch modes (Quality / Balanced / Save quota / Local only), pin or disable
routes, and add any OpenRouter model with provider options. From the review screen, use **Re-run with…** or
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
| Fact-check agent (LangGraph: fact-check API → stats → legal RAG → judge) | Next |
| Metric loaders (NCRB, JJM, PMGSY, MoSPI), ECI results + affidavits | Next |
| Google News link decoding (links are redirect wrappers) | Next |
| Service worker (Serwist) + Web Push alerts | Next |
| Tile Worker deploy, CI deploy jobs | Next |

## Rules this codebase enforces

- Public endpoints read only **approved** analyses and **published** stories.
- Full article text stays private; the public site shows headlines, short excerpts and links.
- Propaganda spans and stance evidence must be exact quotes found in the article. Anything else is dropped.
- The scraper refuses private/LAN addresses (SSRF guard) and respects robots.txt.
- Same rubric for every party; party colours are never used to encode scores.
