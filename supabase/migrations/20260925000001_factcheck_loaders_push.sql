-- Fact-check agent, stats loaders, Web Push.

-- ---------------------------------------------------------------------------
-- Fact-check agent: the AI suggestion is kept separate from the editor's verdict.
-- ---------------------------------------------------------------------------
alter table claims
  add column suggested_verdict      verdict,
  add column suggested_explanation  text,
  add column suggested_confidence   real,
  add column factcheck_status       text not null default 'none'
    check (factcheck_status in ('none', 'queued', 'running', 'awaiting_review', 'done', 'failed')),
  add column factcheck_thread_id    text,
  add column factcheck_error        text,
  add column factchecked_at         timestamptz;

create index claims_factcheck_status_idx on claims (factcheck_status);

alter table claim_evidence
  add column position   int,              -- 1-based number the judge cites
  add column relevance  real;

create index claim_evidence_claim_idx on claim_evidence (claim_id, position);

alter table factcheck_refs
  add column claimant   text,
  add column title      text,
  add column source     text not null default 'google_factcheck';

-- ---------------------------------------------------------------------------
-- Geography aliases for matching names across datasets (Allahabad → Prayagraj, police commissionerates...).
-- ---------------------------------------------------------------------------
create table geo_aliases (
  id           uuid primary key default uuid_v7(),
  geo_unit_id  uuid not null references geo_units(id) on delete cascade,
  alias        text not null,
  note         text,
  unique (geo_unit_id, alias)
);
create index geo_aliases_alias_idx on geo_aliases (lower(alias));

-- ---------------------------------------------------------------------------
-- National / benchmark values (the scorecard compares against state AND national averages).
-- ---------------------------------------------------------------------------
create table metric_benchmarks (
  metric_id   uuid not null references metrics(id) on delete cascade,
  scope       text not null default 'national',
  period      text not null,
  value       numeric not null,
  source_url  text,
  updated_at  timestamptz not null default now(),
  primary key (metric_id, scope, period)
);

-- ---------------------------------------------------------------------------
-- Loader runs (shown on the admin pipeline-health page).
-- ---------------------------------------------------------------------------
create table loader_runs (
  id           bigint generated always as identity primary key,
  loader       text not null,
  started_at   timestamptz not null default now(),
  finished_at  timestamptz,
  ok           boolean,
  rows_written int,
  unmatched    text[] not null default '{}',
  message      text,
  source       text
);
create index loader_runs_loader_idx on loader_runs (loader, started_at desc);

-- New metrics produced by the loaders.
insert into metrics (key, name_en, name_hi, unit, higher_is_better, source, source_url, govt_reported) values
  ('crime_cases_ipc',        'Cognisable IPC/BNS crimes (cases)', 'संज्ञेय अपराध (मामले)', 'cases', false, 'NCRB Crime in India', 'https://ncrb.gov.in/en/crime-india', true),
  ('crimes_against_women',   'Crimes against women (cases)',     'महिलाओं के विरुद्ध अपराध', 'cases', false, 'NCRB Crime in India', 'https://ncrb.gov.in/en/crime-india', true),
  ('jjm_tap_households',     'Households with tap connections',  'नल कनेक्शन वाले घर',   'households', true, 'Jal Jeevan Mission', 'https://ejalshakti.gov.in/jjmreport/JJMDistrictView.aspx', true),
  ('pmgsy_roads_completed',  'Rural roads completed (count)',    'पूर्ण ग्रामीण सड़कें',   'roads', true, 'PMGSY GeoSadak', 'https://geosadak-pmgsy.nic.in/opendata/', true),
  ('lfpr',                   'Labour force participation (PLFS)', 'श्रम बल भागीदारी दर',  '%', true, 'MoSPI PLFS', 'https://esankhyiki.mospi.gov.in/catalogue-main', true)
on conflict (key) do nothing;

-- ---------------------------------------------------------------------------
-- Web Push
-- ---------------------------------------------------------------------------
alter table push_subscriptions
  add column lang          text not null default 'en',
  add column last_sent_at  timestamptz,
  add column failures      int not null default 0;
create index push_subscriptions_topics_idx on push_subscriptions using gin (topics);

create table push_deliveries (
  id               bigint generated always as identity primary key,
  subscription_id  uuid references push_subscriptions(id) on delete cascade,
  story_id         uuid references stories(id) on delete cascade,
  sent_at          timestamptz not null default now(),
  ok               boolean not null,
  status           int,
  unique (subscription_id, story_id)
);

-- RLS for the new tables (API uses its own role; anon gets nothing here except benchmarks).
alter table geo_aliases enable row level security;
alter table metric_benchmarks enable row level security;
alter table loader_runs enable row level security;
alter table push_deliveries enable row level security;
create policy metric_benchmarks_public_read on metric_benchmarks for select to anon, authenticated using (true);
create policy geo_aliases_public_read on geo_aliases for select to anon, authenticated using (true);
