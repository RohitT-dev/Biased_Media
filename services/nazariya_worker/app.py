"""Procrastinate app (Postgres-backed job queue).

Queues:
  io            feed polling, page fetching (many concurrent, network-bound)
  cpu           normalise, dedupe, geotag, heartbeat
  local-llm     GTX 1050 / Mac Ollama (embeddings, triage) — keep concurrency low (4 GB VRAM)
  cloud-llm     OpenRouter / Gemini analysis
  ollama-cloud  summaries, cleanup, admin feedback

Before first run:  procrastinate --app=nazariya_worker.app.app schema --apply
"""

from __future__ import annotations

from procrastinate import App, PsycopgConnector

from nazariya_core.settings import get_settings

app = App(
    connector=PsycopgConnector(conninfo=get_settings().database_url),
    import_paths=["nazariya_worker.tasks"],
)
