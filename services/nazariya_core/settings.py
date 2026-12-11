from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration. Values come from environment variables / `.env`."""

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    env: str = "local"

    # Database — local Supabase (`supabase start`) by default. Direct connection: the worker needs LISTEN/NOTIFY.
    database_url: str = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

    # Auth
    supabase_url: str = "http://127.0.0.1:54321"
    supabase_jwt_secret: str = ""
    supabase_service_role_key: str = ""  # backend/CLI only (e.g. `nazariya grant-role`); never expose to browsers

    # LLM
    openrouter_api_key: str = ""
    gemini_api_key: str = ""
    ollama_cloud_api_key: str = ""
    anthropic_api_key: str = ""  # Claude (paid; only used while today's spend is under LLM_PAID_CAP_USD)
    ollama_nodes: str = ""  # "gtx=http://192.168.1.50:11434,mac=http://192.168.1.60:11434"
    llm_paid_cap_usd: float = 0.0
    llm_routes_ttl_seconds: int = 30  # hot-reload interval for model_routes / settings

    # External data
    google_factcheck_api_key: str = ""
    data_gov_in_api_key: str = ""
    # Loader sources (see README → Stats loaders). Resource IDs / URLs change; set them per deployment.
    ncrb_ipc_resource_id: str = ""        # data.gov.in resource with district-wise IPC crimes
    ncrb_women_resource_id: str = ""      # data.gov.in resource with district-wise crimes against women
    jjm_source_url: str = ""              # CSV/JSON export of the JJM district view
    pmgsy_source_url: str = ""            # CSV/GeoJSON from PMGSY GeoSadak open data

    # Fact-check agent
    factcheck_daily_cap: int = 60         # automatic fact-checks per day (manual ones from the admin are not capped)
    factcheck_min_checkworthiness: float = 0.75

    # Web Push (generate with `nazariya vapid-keys`)
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:alerts@example.org"
    push_min_hours_between: float = 20.0  # at most ~1 alert per subscriber per day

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
