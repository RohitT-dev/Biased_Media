-- Claude node + starter routes.
--
-- Claude has no free tier, so every route is `is_paid`: the router skips them while today's paid spend is at or
-- above the cap (LLM_PAID_CAP_USD in .env AND llm_settings.paid_cap_usd — the lower one wins; both default to 0).
-- Raise both to turn Claude on. Cost per call is computed from the prices in `params` (USD per 1M tokens).
--
-- privacy_ok = false keeps the existing rule: internal/admin text only goes to local Ollama or Ollama Cloud.
-- Flip it in the table if you're comfortable sending internal text to the Anthropic API.

insert into llm_nodes (id, kind, base_url, api_key_env, privacy_ok, daily_request_quota, notes) values
  ('anthropic', 'anthropic', 'https://api.anthropic.com/v1', 'ANTHROPIC_API_KEY', false, null,
   'Claude via the Messages API; paid per token, kept under the daily paid cap')
on conflict (id) do nothing;

insert into model_routes (stage, node_id, model, priority, params, is_paid, context_window) values
  -- analysis: Sonnet as a paid fallback behind the free routes; Opus for escalations on hard/contentious items
  ('analyse',         'anthropic', 'claude-sonnet-5-5', 60,
     '{"temperature": 0, "max_tokens": 8192, "price_in_per_mtok": 2, "price_out_per_mtok": 10}', true, 1000000),
  ('analyse',         'anthropic', 'claude-opus-5-5',   80,
     '{"temperature": 0, "max_tokens": 8192, "price_in_per_mtok": 4, "price_out_per_mtok": 20}', true, 1000000),
  -- fact-check judge: needs careful citation of evidence
  ('factcheck_judge', 'anthropic', 'claude-sonnet-5-5', 40,
     '{"temperature": 0, "max_tokens": 4096, "price_in_per_mtok": 2, "price_out_per_mtok": 10}', true, 1000000)
on conflict (stage, node_id, model) do nothing;
