# One image for API + workers (different commands in docker-compose).
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-dev --no-install-project || uv sync --no-dev --no-install-project --no-cache

COPY nazariya_core ./nazariya_core
COPY nazariya_api ./nazariya_api
COPY nazariya_worker ./nazariya_worker
RUN uv sync --no-dev

ENV PATH="/app/.venv/bin:$PATH"
RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["uvicorn", "nazariya_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
