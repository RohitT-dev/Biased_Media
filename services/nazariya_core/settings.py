from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration. Values come from environment variables / `.env`."""

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    env: str = "local"

    # Database — use the DIRECT connection string (worker needs LISTEN/NOTIFY).
    database_url: str = "postgresql://postgres:postgres@localhost:54322/postgres"

    # Auth
    supabase_url: str = ""
    supabase_jwt_secret: str = ""

    # LLM
    openrouter_api_key: str = ""
    gemini_api_key: str = ""
    ollama_cloud_api_key: str = ""
    ollama_nodes: str = ""  # "gtx=http://192.168.1.50:11434,mac=http://192.168.1.60:11434"
    llm_paid_cap_usd: float = 0.0
    llm_routes_ttl_seconds: int = 30  # hot-reload interval for model_routes / settings

    # External data
    google_factcheck_api_key: str = ""
    data_gov_in_api_key: str = ""

    # API
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000", "http://localhost:3001"])
    web_revalidate_url: str = ""
    revalidate_secret: str = ""

    # Fetching
    user_agent: str = "NazariyaBot/0.1 (news analysis; respects robots.txt)"
    fetch_timeout_seconds: float = 20.0
    fetch_max_bytes: int = 5_000_000
    per_domain_rps: float = 1.0

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        if url.startswith("postgresql://"):
            return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
        return url

    def ollama_node_urls(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for pair in self.ollama_nodes.split(","):
            if "=" in pair:
                name, url = pair.split("=", 1)
                out[name.strip()] = url.strip().rstrip("/")
        return out

    def api_key_for(self, env_name: str | None) -> str:
        if not env_name:
            return ""
        return str(getattr(self, env_name.lower(), "") or "")


@lru_cache
def get_settings() -> Settings:
    return Settings()
