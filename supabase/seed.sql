-- Nazariya seed data (idempotent). Run after migrations: `supabase db reset` runs it locally.
-- Everything marked VERIFY must be checked before it's relied on publicly.

-- ---------------------------------------------------------------------------
-- Geography: state row only. Districts/ACs come from the geo loader (LGD + DataMeet shapes).
-- ---------------------------------------------------------------------------
insert into geo_units (level, code, state_code, name_en, name_hi, slug)
values ('state', '9', 'UP', 'Uttar Pradesh', 'उत्तर प्रदेश', 'up')   -- LGD state code 9
on conflict (level, code) do nothing;

-- ---------------------------------------------------------------------------
-- Parties (all parties are in scope; this is the starter set for UP). VERIFY abbreviations/status against ECI.
-- ---------------------------------------------------------------------------
insert into parties (slug, name_en, name_hi, abbreviation, eci_status, aliases) values
  ('bjp',  'Bharatiya Janata Party',          'भारतीय जनता पार्टी',        'BJP',    'national', '{"Bhajpa","भाजपा"}'),
  ('inc',  'Indian National Congress',        'भारतीय राष्ट्रीय कांग्रेस',  'INC',    'national', '{"Congress","कांग्रेस"}'),
  ('sp',   'Samajwadi Party',                 'समाजवादी पार्टी',           'SP',     'state',    '{"सपा"}'),
  ('bsp',  'Bahujan Samaj Party',             'बहुजन समाज पार्टी',         'BSP',    'national', '{"बसपा"}'),
  ('rld',  'Rashtriya Lok Dal',               'राष्ट्रीय लोक दल',           'RLD',    'state',    '{"रालोद"}'),
  ('ads',  'Apna Dal (Soneylal)',             'अपना दल (सोनेलाल)',         'AD(S)',  'state',    '{"Apna Dal"}'),
  ('sbsp', 'Suheldev Bharatiya Samaj Party',  'सुहेलदेव भारतीय समाज पार्टी', 'SBSP',   'registered_unrecognised', '{"सुभासपा"}'),
  ('nishad', 'Nirbal Indian Shoshit Hamara Aam Dal', 'निषाद पार्टी',       'NISHAD', 'registered_unrecognised', '{"Nishad Party"}'),
  ('aap',  'Aam Aadmi Party',                 'आम आदमी पार्टी',            'AAP',    'national', '{"आप"}'),
  ('aimim','All India Majlis-e-Ittehadul Muslimeen', 'ऑल इंडिया मजलिस-ए-इत्तेहादुल मुस्लिमीन', 'AIMIM', 'state', '{"MIM"}'),
  ('asp',  'Aazad Samaj Party (Kanshi Ram)',  'आज़ाद समाज पार्टी (कांशीराम)', 'ASP(KR)', 'registered_unrecognised', '{"Azad Samaj Party","Bhim Army"}'),
  ('cpim', 'Communist Party of India (Marxist)', 'भारतीय कम्युनिस्ट पार्टी (मार्क्सवादी)', 'CPI(M)', 'national', '{}'),
  ('cpi',  'Communist Party of India',        'भारतीय कम्युनिस्ट पार्टी',   'CPI',    'state',    '{}')
on conflict (slug) do nothing;

insert into alliances (slug, name) values
  ('nda', 'National Democratic Alliance'),
  ('india', 'Indian National Developmental Inclusive Alliance')
on conflict (slug) do nothing;

-- Alliance membership. valid_from left NULL until verified with a source (VERIFY + add source_url).
insert into party_alliance (party_id, alliance_id)
select p.id, a.id
from (values ('bjp','nda'), ('ads','nda'), ('nishad','nda'), ('sbsp','nda'), ('rld','nda'),
             ('inc','india'), ('sp','india')) as m(party, alliance)
join parties p on p.slug = m.party
join alliances a on a.slug = m.alliance
where not exists (select 1 from party_alliance pa where pa.party_id = p.id and pa.alliance_id = a.id);

-- ---------------------------------------------------------------------------
-- Outlets + feeds. Feeds are unverified until `nazariya feeds check` confirms they parse.
-- ---------------------------------------------------------------------------
insert into outlets (slug, name, domain, languages, scope) values
  ('the-hindu',        'The Hindu',          'thehindu.com',           '{en}', 'national'),
  ('indian-express',   'The Indian Express', 'indianexpress.com',      '{en}', 'national'),
  ('times-of-india',   'Times of India',     'timesofindia.indiatimes.com', '{en}', 'national'),
  ('hindustan-times',  'Hindustan Times',    'hindustantimes.com',     '{en}', 'national'),
  ('ndtv',             'NDTV',               'ndtv.com',               '{en}', 'national'),
  ('the-wire',         'The Wire',           'thewire.in',             '{en}', 'national'),
  ('scroll',           'Scroll',             'scroll.in',              '{en}', 'national'),
  ('the-print',        'ThePrint',           'theprint.in',            '{en}', 'national'),
  ('opindia',          'OpIndia',            'opindia.com',            '{en}', 'national'),
  ('amar-ujala',       'Amar Ujala',         'amarujala.com',          '{hi}', 'national'),
  ('dainik-bhaskar',   'Dainik Bhaskar',     'bhaskar.com',            '{hi}', 'national'),
  ('pib',              'Press Information Bureau', 'pib.gov.in',       '{en,hi}', 'national'),
  ('google-news',      'Google News (aggregator)', 'news.google.com', '{en,hi}', 'national')
on conflict (slug) do nothing;

insert into feeds (outlet_id, url, kind, section, state_code, language)
select o.id, f.url, f.kind::feed_kind, f.section, f.state_code, f.language
from (values
  ('the-hindu',       'https://www.thehindu.com/news/national/feeder/default.rss',                 'rss',   'national', null, 'en'),
  ('the-hindu',       'https://www.thehindu.com/news/national/other-states/feeder/default.rss',    'rss',   'states',   null, 'en'),
  ('indian-express',  'https://indianexpress.com/section/india/feed/',                             'rss',   'india',    null, 'en'),
  ('indian-express',  'https://indianexpress.com/section/cities/lucknow/feed/',                    'rss',   'lucknow',  'UP', 'en'),
  ('hindustan-times', 'https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml',           'rss',   'india',    null, 'en'),
  ('hindustan-times', 'https://www.hindustantimes.com/feeds/rss/cities/lucknow-news/rssfeed.xml',  'rss',   'lucknow',  'UP', 'en'),
  ('ndtv',            'https://feeds.feedburner.com/ndtvnews-india-news',                          'rss',   'india',    null, 'en'),
  ('the-wire',        'https://thewire.in/rss',                                                     'rss',   'all',      null, 'en'),
  ('scroll',          'https://feeds.feedburner.com/ScrollinArticles.rss',                         'rss',   'all',      null, 'en'),
  ('the-print',       'https://theprint.in/feed/',                                                 'rss',   'all',      null, 'en'),
  ('opindia',         'https://www.opindia.com/feed/',                                             'rss',   'all',      null, 'en'),
  ('pib',             'https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3',                   'pib',   'releases', null, 'en'),
  ('google-news',     'https://news.google.com/rss/search?q=Uttar+Pradesh&hl=en-IN&gl=IN&ceid=IN:en', 'gnews', 'up-en', 'UP', 'en'),
  ('google-news',     'https://news.google.com/rss/search?q=%E0%A4%89%E0%A4%A4%E0%A5%8D%E0%A4%A4%E0%A4%B0+%E0%A4%AA%E0%A5%8D%E0%A4%B0%E0%A4%A6%E0%A5%87%E0%A4%B6&hl=hi&gl=IN&ceid=IN:hi', 'gnews', 'up-hi', 'UP', 'hi')
) as f(outlet, url, kind, section, state_code, language)
join outlets o on o.slug = f.outlet
on conflict (url) do nothing;
-- Times of India, Amar Ujala and Dainik Bhaskar feeds: add once their current RSS URLs are confirmed (VERIFY).

-- ---------------------------------------------------------------------------
-- Map metrics (definitions only; values come from loaders)
-- ---------------------------------------------------------------------------
insert into metrics (key, name_en, name_hi, unit, higher_is_better, source, source_url, govt_reported) values
  ('crime_rate_ipc',       'Crime rate (cognisable crimes)', 'अपराध दर',          'per lakh population', false, 'NCRB Crime in India', 'https://ncrb.gov.in/en/crime-india', true),
  ('jjm_tap_coverage_pct', 'Households with tap water',      'नल जल कवरेज',       '%',                   true,  'Jal Jeevan Mission', 'https://ejalshakti.gov.in/jjmreport/JJMDistrictView.aspx', true),
  ('pmgsy_km_completed',   'Rural roads completed (PMGSY)',  'ग्रामीण सड़कें (PMGSY)', 'km',             true,  'PMGSY GeoSadak',     'https://geosadak-pmgsy.nic.in/opendata/', true),
  ('unemployment_rate',    'Unemployment rate (PLFS)',        'बेरोज़गारी दर',       '%',                   false, 'MoSPI PLFS',         'https://esankhyiki.mospi.gov.in/catalogue-main', true)
on conflict (key) do nothing;

-- ---------------------------------------------------------------------------
-- LLM nodes + routes (smart router). Model IDs change often — edit them in the admin.
-- ---------------------------------------------------------------------------
insert into llm_nodes (id, kind, base_url, api_key_env, privacy_ok, daily_request_quota, notes) values
  ('gtx',          'ollama_local', 'http://gtx.lan:11434/v1',                 null,                   true,  null, 'GTX 1050 4 GB — one model loaded at a time'),
  ('mac',          'ollama_local', 'http://mac.lan:11434/v1',                 null,                   true,  null, 'Only when awake; health-checked'),
  ('ollama-cloud', 'ollama_cloud', 'https://ollama.com/v1',                   'OLLAMA_CLOUD_API_KEY', true,  null, 'Subscription; does not train on prompts'),
  ('openrouter',   'openrouter',   'https://openrouter.ai/api/v1',            'OPENROUTER_API_KEY',   false, 1000, ':free models — 1,000 req/day with the $10 credit'),
  ('gemini',       'gemini',       'https://generativelanguage.googleapis.com/v1beta/openai/', 'GEMINI_API_KEY', false, 500, 'Free tier; limits vary per model (check AI Studio)')
on conflict (id) do nothing;

insert into model_routes (stage, node_id, model, priority, params, is_paid, context_window) values
  -- embeddings: local only
  ('embed',           'gtx',          'bge-m3',                     10, '{}', false, 8192),
  ('embed',           'mac',          'bge-m3',                     20, '{}', false, 8192),
  -- triage: small local model first, escalate if needed
  ('triage',          'gtx',          'qwen3:4b',                   10, '{"temperature": 0}', false, 32768),
  ('triage',          'mac',          'qwen3:8b',                   20, '{"temperature": 0}', false, 32768),
  ('triage',          'ollama-cloud', 'gpt-oss:120b',               30, '{"temperature": 0}', false, 131072),
  -- cleanup / summaries / admin feedback: Ollama Cloud first
  ('cleanup',         'ollama-cloud', 'gpt-oss:120b',               10, '{"temperature": 0}', false, 131072),
  ('cleanup',         'gtx',          'qwen3:4b',                   20, '{"temperature": 0}', false, 32768),
  ('summarise',       'ollama-cloud', 'gpt-oss:120b',               10, '{"temperature": 0.2}', false, 131072),
  ('summarise',       'gtx',          'qwen3:4b',                   30, '{"temperature": 0.2}', false, 32768),
  ('feedback',        'ollama-cloud', 'gpt-oss:120b',               10, '{"temperature": 0.3}', false, 131072),
  -- analysis: free hosted first, with OpenRouter provider options
  ('analyse',         'openrouter',   'meta-llama/llama-3.3-70b-instruct:free', 10,
     '{"temperature": 0, "provider": {"require_parameters": true, "quantizations": ["fp8", "bf16", "fp16"], "sort": "price"}}', false, 65536),
  ('analyse',         'gemini',       'gemini-2.5-flash',           20, '{"temperature": 0}', false, 1000000),
  ('analyse',         'ollama-cloud', 'gpt-oss:120b',               30, '{"temperature": 0}', false, 131072),
  ('analyse',         'openrouter',   'openrouter/auto',            90,
     '{"plugins": [{"id": "auto-router", "allowed_models": ["google/*", "meta-llama/*", "qwen/*"]}], "provider": {"require_parameters": true}}', true, 128000),
  -- fact-check planner (extracts what to look up) + judge
  ('factcheck_plan',  'ollama-cloud', 'gpt-oss:120b',               10, '{"temperature": 0}', false, 131072),
  ('factcheck_plan',  'gtx',          'qwen3:4b',                   20, '{"temperature": 0}', false, 32768),
  ('factcheck_judge', 'gemini',       'gemini-2.5-flash',           10, '{"temperature": 0}', false, 1000000),
  ('factcheck_judge', 'ollama-cloud', 'gpt-oss:120b',               20, '{"temperature": 0}', false, 131072)
on conflict (stage, node_id, model) do nothing;

insert into llm_settings (id, mode, paid_cap_usd) values (1, 'balanced', 0)
on conflict (id) do nothing;
