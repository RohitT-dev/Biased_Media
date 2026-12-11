-- Claude (Anthropic Messages API) as an LLM node kind.
-- Kept in its own migration: a new enum value can't be used in the transaction that adds it.
alter type llm_node_kind add value if not exists 'anthropic';
