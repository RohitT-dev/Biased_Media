-- Nazariya — initial schema
-- Source of truth for the database. Python models mirror this; TS types are generated from the API.
-- Target: Supabase Postgres (15+) with PostGIS, pgvector, pg_trgm.

create extension if not exists postgis;
create extension if not exists vector;
create extension if not exists pg_trgm;
create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------------

-- Time-ordered UUIDv7 (Postgres < 18 has no built-in).
create or replace function uuid_v7() returns uuid
language plpgsql volatile as $$
declare
  ts_ms bigint := floor(extract(epoch from clock_timestamp()) * 1000);
  b bytea := gen_random_bytes(16);
begin
  b := set_byte(b, 0, ((ts_ms >> 40) & 255)::int);
  b := set_byte(b, 1, ((ts_ms >> 32) & 255)::int);
  b := set_byte(b, 2, ((ts_ms >> 24) & 255)::int);
  b := set_byte(b, 3, ((ts_ms >> 16) & 255)::int);
  b := set_byte(b, 4, ((ts_ms >> 8) & 255)::int);
  b := set_byte(b, 5, (ts_ms & 255)::int);
  b := set_byte(b, 6, (get_byte(b, 6) & 15) | 112);   -- version 7
  b := set_byte(b, 8, (get_byte(b, 8) & 63) | 128);   -- RFC 4122 variant
  return encode(b, 'hex')::uuid;
end $$;

create or replace function set_updated_at() returns trigger
language plpgsql as $$
begin
  new.updated_at := now();
  return new;
end $$;

-- ---------------------------------------------------------------------------
-- Enums
-- ---------------------------------------------------------------------------

create type geo_level as enum ('state', 'district', 'ac', 'pc');
create type article_status as enum ('discovered', 'fetched', 'extracted', 'normalised', 'duplicate', 'skipped', 'failed', 'analysed');
create type review_status as enum ('draft', 'approved', 'rejected', 'superseded');
create type verdict as enum ('true', 'mostly_true', 'misleading', 'false', 'unverifiable');
create type claim_type as enum ('statistic', 'legal', 'event', 'quote', 'other');
create type project_status as enum ('planned', 'under_construction', 'completed', 'stalled');
create type story_status as enum ('open', 'published', 'hidden');
create type feed_kind as enum ('rss', 'sitemap', 'gnews', 'gdelt', 'pib');
create type app_role as enum ('reviewer', 'editor', 'data_admin', 'owner');
create type llm_node_kind as enum ('ollama_local', 'ollama_cloud', 'openrouter', 'gemini', 'openai_compat');
create type routing_mode as enum ('quality', 'balanced', 'save_quota', 'local_only');
create type privacy_class as enum ('public', 'internal', 'admin');

-- ---------------------------------------------------------------------------
-- Geography
-- ---------------------------------------------------------------------------

create table geo_units (
  id          uuid primary key default uuid_v7(),
  level       geo_level not null,
  code        text not null,                 -- LGD code (state/district) or ECI number (ac/pc), namespaced by state for ac/pc: 'UP-173'
  state_code  text not null,                 -- 'UP'
  parent_id   uuid references geo_units(id),
  ac_no       int,
  name_en     text not null,
  name_hi     text,
  slug        text not null,
  geom        geometry(MultiPolygon, 4326),
  centroid    geometry(Point, 4326),
  population  bigint,
  created_at  timestamptz not null default now(),
  unique (level, code),
  unique (state_code, level, slug)
);
create index geo_units_geom_idx on geo_units using gist (geom);
create index geo_units_parent_idx on geo_units (parent_id);
create index geo_units_name_trgm on geo_units using gin (name_en gin_trgm_ops);

-- ---------------------------------------------------------------------------
-- Sources
-- ---------------------------------------------------------------------------

create table outlets (
  id            uuid primary key default uuid_v7(),
  slug          text not null unique,
  name          text not null,
  domain        text not null unique,
  languages     text[] not null default '{en}',
  scope         text not null default 'national',  -- national | state | regional
  state_code    text,
  owner         text,
  notes         text,
  active        boolean not null default true,
  created_at    timestamptz not null default now()
);

create table feeds (
  id                   uuid primary key default uuid_v7(),
  outlet_id            uuid references outlets(id) on delete cascade,
  url                  text not null unique,
  kind                 feed_kind not null default 'rss',
  section              text,
  state_code           text,
  language             text,
  active               boolean not null default true,
  verified             boolean not null default false,   -- set true once the feed is confirmed to parse
  poll_minutes         int not null default 15,
  last_polled_at       timestamptz,
  last_ok_at           timestamptz,
  consecutive_failures int not null default 0,
  last_error           text,
  created_at           timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Content
-- ---------------------------------------------------------------------------

create table articles (
  id                uuid primary key default uuid_v7(),
  outlet_id         uuid references outlets(id),
  feed_id           uuid references feeds(id) on delete set null,
  url               text not null,
  url_hash          text not null unique,          -- sha256 of the normalised URL
  canonical_url     text,
  title             text,
  feed_summary      text,
  author            text,
  published_at      timestamptz,
  discovered_at     timestamptz not null default now(),
  fetched_at        timestamptz,
  lang              text,
  excerpt           text,                          -- short public excerpt (<= 300 chars)
  body              text,                          -- PRIVATE: full text, never exposed publicly
  body_archived_at  timestamptz,                   -- body moved to R2 to save DB space
  minhash           int[],                         -- near-duplicate signature
  status            article_status not null default 'discovered',
  is_civic          boolean,                       -- set by local triage
  duplicate_of      uuid references articles(id),
  error             text,
  embedding         halfvec(1024),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
create index articles_status_idx on articles (status);
create index articles_published_idx on articles (published_at desc);
create index articles_outlet_idx on articles (outlet_id, published_at desc);
create index articles_embedding_idx on articles using hnsw (embedding halfvec_cosine_ops);
create index articles_title_trgm on articles using gin (title gin_trgm_ops);
create index articles_fts_en on articles using gin (to_tsvector('english', coalesce(title, '') || ' ' || coalesce(excerpt, '')));
create trigger articles_updated_at before update on articles for each row execute function set_updated_at();

create table article_versions (
  id          bigint generated always as identity primary key,
  article_id  uuid not null references articles(id) on delete cascade,
  title       text,
  body_sha256 text,
  seen_at     timestamptz not null default now()
);

create table stories (
  id                 uuid primary key default uuid_v7(),
  title              text not null,               -- title of the first article
  neutral_title      text,                        -- editor-written or model-suggested
  summary            text,
  state_codes        text[] not null default '{}',
  outlet_count       int not null default 0,
  first_seen_at      timestamptz not null default now(),
  last_seen_at       timestamptz not null default now(),
  status             story_status not null default 'open',
  centroid           halfvec(1024),
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);
create index stories_last_seen_idx on stories (last_seen_at desc);
create index stories_centroid_idx on stories using hnsw (centroid halfvec_cosine_ops);
create trigger stories_updated_at before update on stories for each row execute function set_updated_at();

create table story_members (
  story_id    uuid not null references stories(id) on delete cascade,
  article_id  uuid not null references articles(id) on delete cascade,
  similarity  real,
  added_at    timestamptz not null default now(),
  primary key (story_id, article_id)
);
create unique index story_members_article_uq on story_members (article_id);

create table article_geo (
  article_id   uuid not null references articles(id) on delete cascade,
  geo_unit_id  uuid not null references geo_units(id) on delete cascade,
  confidence   real not null default 1,
  method       text not null default 'gazetteer',   -- gazetteer | llm | admin
  primary key (article_id, geo_unit_id)
);
create index article_geo_unit_idx on article_geo (geo_unit_id);

-- ---------------------------------------------------------------------------
-- Politics
-- ---------------------------------------------------------------------------

create table parties (
  id            uuid primary key default uuid_v7(),
  slug          text not null unique,
  name_en       text not null,
  name_hi       text,
  abbreviation  text,
  aliases       text[] not null default '{}',
  eci_status    text,                 -- national | state | registered_unrecognised
  identity_hex  text,                 -- identity chip only; never used to colour scores
  created_at    timestamptz not null default now()
);

create table alliances (
  id    uuid primary key default uuid_v7(),
  slug  text not null unique,
  name  text not null
);

create table party_alliance (
  id           uuid primary key default uuid_v7(),
  party_id     uuid not null references parties(id) on delete cascade,
  alliance_id  uuid not null references alliances(id) on delete cascade,
  valid_from   date,                 -- null = start date not yet verified
  valid_to     date,
  source_url   text
);
create index party_alliance_party_idx on party_alliance (party_id);

create table politicians (
  id          uuid primary key default uuid_v7(),
  name_en     text not null,
  name_hi     text,
  aliases     text[] not null default '{}',
  party_id    uuid references parties(id),
  created_at  timestamptz not null default now()
);
create index politicians_name_trgm on politicians using gin (name_en gin_trgm_ops);

create table terms (
  id             uuid primary key default uuid_v7(),
  politician_id  uuid not null references politicians(id) on delete cascade,
  geo_unit_id    uuid not null references geo_units(id),
  house          text not null,         -- vidhan_sabha | lok_sabha
  party_id       uuid references parties(id),
  elected_on     date,
  ended_on       date,
  source_url     text
);

create table affidavits (
  id               uuid primary key default uuid_v7(),
  politician_id    uuid not null references politicians(id) on delete cascade,
  election_year    int not null,
  criminal_cases   int,
  serious_cases    int,
  assets_inr       bigint,
  liabilities_inr  bigint,
  education        text,
  source_url       text not null
);

-- ---------------------------------------------------------------------------
-- Analysis (AI output — always draft until reviewed)
-- ---------------------------------------------------------------------------

create table analyses (
  id              uuid primary key default uuid_v7(),
  article_id      uuid not null references articles(id) on delete cascade,
  stage           text not null,             -- analyse | summarise | cleanup ...
  model           text not null,
  node_id         text,
  prompt_version  text not null,
  status          review_status not null default 'draft',
  summary         text,
  topics          text[] not null default '{}',
  entities        jsonb not null default '[]',
  confidence      real,
  raw             jsonb,
  reviewer_id     uuid,
  reviewed_at     timestamptz,
  review_note     text,
  created_at      timestamptz not null default now(),
  unique (article_id, stage, prompt_version, model)
);
create index analyses_status_idx on analyses (status, created_at);

create table stances (
  analysis_id  uuid not null references analyses(id) on delete cascade,
  party_id     uuid not null references parties(id),
  score        smallint not null check (score between -2 and 2),
  reasoning    text not null,
  evidence     jsonb not null default '[]',   -- [{quote, start, end}]
  primary key (analysis_id, party_id)
);

create table propaganda_spans (
  id           uuid primary key default uuid_v7(),
  analysis_id  uuid not null references analyses(id) on delete cascade,
  technique    text not null,                 -- SemEval-2020 Task 11 taxonomy
  start_char   int not null,
  end_char     int not null,
  quote        text not null,
  explanation  text,
  accepted     boolean                        -- null = not reviewed
);

create table claims (
  id                   uuid primary key default uuid_v7(),
  analysis_id          uuid references analyses(id) on delete cascade,
  article_id           uuid not null references articles(id) on delete cascade,
  text                 text not null,
  type                 claim_type not null default 'other',
  checkworthiness      real,
  verdict              verdict,
  verdict_explanation  text,
  status               review_status not null default 'draft',
  model                text,
  reviewer_id          uuid,
  reviewed_at          timestamptz,
  created_at           timestamptz not null default now()
);
create index claims_status_idx on claims (status);

create table claim_evidence (
  id            uuid primary key default uuid_v7(),
  claim_id      uuid not null references claims(id) on delete cascade,
  kind          text not null,           -- factcheck | stat | legal | web
  title         text,
  snippet       text,
  source_url    text,
  ref_id        text,
  retrieved_at  timestamptz not null default now()
);

create table factcheck_refs (
  id            uuid primary key default uuid_v7(),
  claim_text    text not null,
  publisher     text,
  url           text not null unique,
  rating        text,
  lang          text,
  reviewed_at   timestamptz,
  embedding     halfvec(1024)
);

-- ---------------------------------------------------------------------------
-- Stats + map data
-- ---------------------------------------------------------------------------

create table metrics (
  id                uuid primary key default uuid_v7(),
  key               text not null unique,     -- 'crime_rate_ipc', 'jjm_tap_coverage_pct'
  name_en           text not null,
  name_hi           text,
  unit              text,
  higher_is_better  boolean,
  source            text not null,
  source_url        text,
  govt_reported     boolean not null default true
);

create table metric_values (
  metric_id    uuid not null references metrics(id) on delete cascade,
  geo_unit_id  uuid not null references geo_units(id) on delete cascade,
  period       text not null,                -- '2024', '2024-Q2', '2026-09'
  value        numeric not null,
  source_url   text,
  updated_at   timestamptz not null default now(),
  primary key (metric_id, geo_unit_id, period)
);

create table crime_stats (
  geo_unit_id    uuid not null references geo_units(id) on delete cascade,
  year           int not null,
  crime_head     text not null,
  cases          int,
  rate_per_lakh  numeric,
  source_url     text,
  primary key (geo_unit_id, year, crime_head)
);

create table projects (
  id           uuid primary key default uuid_v7(),
  name         text not null,
  kind         text not null,          -- road | expressway | bridge | hospital ...
  agency       text,
  scheme       text,
  status       project_status not null default 'planned',
  start_date   date,
  target_date  date,
  actual_date  date,
  cost_cr      numeric,
  geom         geometry(Geometry, 4326),
  source_url   text,
  verified     boolean not null default false,
  notes        text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create index projects_geom_idx on projects using gist (geom);
create trigger projects_updated_at before update on projects for each row execute function set_updated_at();

create table scheme_metrics (
  id             uuid primary key default uuid_v7(),
  geo_unit_id    uuid not null references geo_units(id) on delete cascade,
  scheme         text not null,
  level          text not null check (level in ('central', 'state')),
  target         numeric,
  achieved       numeric,
  unit           text,
  period         text not null,
  govt_reported  boolean not null default true,
  source_url     text,
  unique (geo_unit_id, scheme, period)
);

-- ---------------------------------------------------------------------------
-- Legal reference corpus
-- ---------------------------------------------------------------------------

create table legal_docs (
  id          uuid primary key default uuid_v7(),
  title       text not null,
  kind        text not null,         -- constitution | act | rules | judgment
  year        int,
  source_url  text
);

create table legal_chunks (
  id         uuid primary key default uuid_v7(),
  doc_id     uuid not null references legal_docs(id) on delete cascade,
  ref        text not null,           -- 'Article 21', 'Section 3(1)'
  text       text not null,
  embedding  halfvec(1024)
);
create index legal_chunks_embedding_idx on legal_chunks using hnsw (embedding halfvec_cosine_ops);

-- ---------------------------------------------------------------------------
-- LLM operations (smart router)
-- ---------------------------------------------------------------------------

create table llm_nodes (
  id                   text primary key,          -- 'gtx', 'mac', 'ollama-cloud', 'openrouter', 'gemini'
  kind                 llm_node_kind not null,
  base_url             text not null,             -- OpenAI-compatible base URL
  api_key_env          text,                      -- name of env var holding the key (never the key itself)
  privacy_ok           boolean not null default false,  -- may receive admin/internal text
  daily_request_quota  int,                       -- null = unlimited
  requests_today       int not null default 0,
  quota_day            date not null default current_date,
  healthy              boolean not null default true,
  last_heartbeat_at    timestamptz,
  latency_p50_ms       int,
  enabled              boolean not null default true,
  notes                text
);

create table model_routes (
  id              uuid primary key default uuid_v7(),
  stage           text not null,        -- embed | triage | cleanup | summarise | analyse | factcheck_judge | feedback
  node_id         text not null references llm_nodes(id) on update cascade,
  model           text not null,
  priority        int not null default 100,     -- lower = preferred in a tie
  params          jsonb not null default '{}',  -- temperature, OpenRouter provider options, auto-router allowed_models...
  is_paid         boolean not null default false,
  context_window  int,
  pinned          boolean not null default false,
  active          boolean not null default true,
  created_at      timestamptz not null default now(),
  unique (stage, node_id, model)
);

create table model_quality (
  stage        text not null,
  model        text not null,
  score        real not null default 0.5,   -- 0..1, from gold-set evals + admin corrections
  samples      int not null default 0,
  corrections  int not null default 0,
  updated_at   timestamptz not null default now(),
  primary key (stage, model)
);

create table llm_settings (
  id              int primary key default 1 check (id = 1),
  mode            routing_mode not null default 'balanced',
  paid_cap_usd    numeric not null default 0,
  weights         jsonb not null default '{"quality": 1.0, "latency": 0.2, "quota": 0.5}',
  updated_at      timestamptz not null default now()
);

create table llm_calls (
  id              bigint generated always as identity primary key,
  stage           text not null,
  node_id         text,
  model           text,
  route_id        uuid,
  routing_reason  text,
  prompt_version  text,
  privacy         privacy_class not null default 'public',
  input_tokens    int,
  output_tokens   int,
  cost_usd        numeric,
  latency_ms      int,
  ok              boolean not null,
  error           text,
  cache_key       text,
  created_at      timestamptz not null default now()
);
create index llm_calls_created_idx on llm_calls (created_at desc);
create index llm_calls_node_day_idx on llm_calls (node_id, created_at);

create table llm_cache (
  cache_key   text primary key,
  output      jsonb not null,
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Editorial ops
-- ---------------------------------------------------------------------------

create table user_roles (
  user_id     uuid primary key,          -- auth.users.id
  role        app_role not null,
  created_at  timestamptz not null default now()
);

create table corrections (
  id            uuid primary key default uuid_v7(),
  target_type   text not null,
  target_id     uuid not null,
  note          text not null,
  published_at  timestamptz not null default now()
);

create table push_subscriptions (
  id          uuid primary key default uuid_v7(),
  endpoint    text not null unique,
  p256dh      text not null,
  auth        text not null,
  topics      text[] not null default '{}',   -- 'ac:UP-173', 'district:UP-162'
  created_at  timestamptz not null default now()
);

create table audit_log (
  id          bigint generated always as identity primary key,
  actor_id    uuid,
  action      text not null,
  table_name  text not null,
  row_id      text,
  before      jsonb,
  after       jsonb,
  at          timestamptz not null default now()
);
create index audit_log_row_idx on audit_log (table_name, row_id);

-- Audit trigger: actor comes from `set local app.actor_id = '<uuid>'` set by the API per request.
create or replace function audit_row() returns trigger
language plpgsql security definer as $$
declare
  actor uuid := nullif(current_setting('app.actor_id', true), '')::uuid;
  rid text;
begin
  if tg_op = 'DELETE' then
    rid := (to_jsonb(old) ->> 'id');
    insert into audit_log (actor_id, action, table_name, row_id, before)
    values (actor, tg_op, tg_table_name, rid, to_jsonb(old));
    return old;
  end if;
  rid := (to_jsonb(new) ->> 'id');
  insert into audit_log (actor_id, action, table_name, row_id, before, after)
  values (actor, tg_op, tg_table_name, rid,
          case when tg_op = 'UPDATE' then to_jsonb(old) end, to_jsonb(new));
  return new;
end $$;

do $$
declare t text;
begin
  foreach t in array array['analyses', 'claims', 'stances', 'propaganda_spans', 'stories',
                           'projects', 'metric_values', 'model_routes', 'llm_settings', 'feeds', 'outlets']
  loop
    execute format('create trigger %I_audit after insert or update or delete on %I
                    for each row execute function audit_row()', t, t);
  end loop;
end $$;

-- ---------------------------------------------------------------------------
-- Published views — the ONLY content the public API / anon role can read
-- ---------------------------------------------------------------------------

create view published_analyses as
select a.id, a.article_id, a.stage, a.summary, a.topics, a.entities, a.model, a.prompt_version, a.reviewed_at
from analyses a
where a.status = 'approved';

create view published_claims as
select c.id, c.article_id, c.text, c.type, c.verdict, c.verdict_explanation, c.reviewed_at
from claims c
where c.status = 'approved' and c.verdict is not null;

create view published_stories as
select s.id, coalesce(s.neutral_title, s.title) as title, s.summary, s.state_codes,
       s.outlet_count, s.first_seen_at, s.last_seen_at
from stories s
where s.status = 'published';

create view published_articles as
select ar.id, ar.outlet_id, ar.url, ar.title, ar.excerpt, ar.published_at, ar.lang,
       sm.story_id
from articles ar
join story_members sm on sm.article_id = ar.id
join stories s on s.id = sm.story_id and s.status = 'published';

-- ---------------------------------------------------------------------------
-- Row-level security (defence in depth; the API uses its own DB role)
-- ---------------------------------------------------------------------------

create or replace function has_role(r app_role) returns boolean
language sql stable security definer as $$
  select exists (
    select 1 from user_roles ur
    where ur.user_id = auth.uid()
      and (ur.role = 'owner' or ur.role = r or (r = 'reviewer' and ur.role = 'editor'))
  );
$$;

do $$
declare t text;
begin
  -- Skip tables that belong to an extension (PostGIS's spatial_ref_sys): the migration role doesn't own them.
  for t in
    select c.relname from pg_class c
    where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p')
      and not exists (select 1 from pg_depend d
                      where d.classid = 'pg_class'::regclass and d.objid = c.oid and d.deptype = 'e')
  loop
    execute format('alter table %I enable row level security', t);
  end loop;
end $$;

-- Public reference data: readable by everyone.
do $$
declare t text;
begin
  foreach t in array array['geo_units', 'outlets', 'parties', 'alliances', 'party_alliance', 'politicians',
                           'terms', 'affidavits', 'metrics', 'metric_values', 'crime_stats', 'scheme_metrics',
                           'factcheck_refs', 'corrections']
  loop
    execute format('create policy %I on %I for select to anon, authenticated using (true)', t || '_public_read', t);
  end loop;
end $$;

create policy projects_public_read on projects for select to anon, authenticated using (verified);

-- Editorial tables: reviewers read, editors write.
do $$
declare t text;
begin
  foreach t in array array['articles', 'analyses', 'stances', 'propaganda_spans', 'claims', 'claim_evidence',
                           'stories', 'story_members', 'article_geo']
  loop
    execute format('create policy %I on %I for select to authenticated using (has_role(''reviewer''))', t || '_staff_read', t);
    execute format('create policy %I on %I for all to authenticated using (has_role(''editor'')) with check (has_role(''editor''))', t || '_editor_write', t);
  end loop;
end $$;

grant select on published_analyses, published_claims, published_stories, published_articles to anon, authenticated;
