"""API response/request models. These drive the OpenAPI schema → generated TypeScript types."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Verdict = Literal["true", "mostly_true", "misleading", "false", "unverifiable"]
RoutingMode = Literal["quality", "balanced", "save_quota", "local_only"]


# ---------------------------------------------------------------- public


class GeoUnit(BaseModel):
    id: str
    level: Literal["state", "district", "ac", "pc"]
    code: str
    state_code: str
    name_en: str
    name_hi: str | None = None
    slug: str
    ac_no: int | None = None


class LocateResult(BaseModel):
    state: GeoUnit | None = None
    district: GeoUnit | None = None
    ac: GeoUnit | None = None
    pc: GeoUnit | None = None


class MetricMeta(BaseModel):
    key: str
    name_en: str
    name_hi: str | None = None
    unit: str | None = None
    higher_is_better: bool | None = None
    source: str
    source_url: str | None = None
    govt_reported: bool


class Choropleth(BaseModel):
    metric: MetricMeta
    level: str
    period: str | None
    values: dict[str, float] = Field(description="geo code → value")
    breaks: list[float] = Field(description="quantile legend breaks (ascending)")
    state_average: float | None = None


class ScorecardMetric(BaseModel):
    metric: MetricMeta
    period: str
    value: float
    state_average: float | None = None
    national_average: float | None = None
    comparison: Literal["better", "worse", "similar", "n/a"]


class Representative(BaseModel):
    name_en: str
    name_hi: str | None = None
    house: str
    party: str | None = None
    party_abbreviation: str | None = None
    criminal_cases: int | None = None
    assets_inr: int | None = None
    affidavit_url: str | None = None


class StoryCard(BaseModel):
    id: str
    title: str
    summary: str | None = None
    outlet_count: int
    first_seen_at: datetime
    last_seen_at: datetime


class Scorecard(BaseModel):
    unit: GeoUnit
    metrics: list[ScorecardMetric]
    representatives: list[Representative]
    stories: list[StoryCard]


class StoryList(BaseModel):
    items: list[StoryCard]
    next_cursor: str | None = None


class StanceOut(BaseModel):
    party_slug: str
    party_abbreviation: str | None = None
    score: int
    reasoning: str


class ClaimOut(BaseModel):
    id: str
    text: str
    type: str
    verdict: Verdict
    verdict_explanation: str | None = None


class ArticleCoverage(BaseModel):
    id: str
    outlet_slug: str | None
    outlet_name: str | None
    url: str
    title: str | None
    excerpt: str | None
    published_at: datetime | None
    lang: str | None
    summary: str | None = None
    stances: list[StanceOut] = []
    propaganda_techniques: dict[str, int] = {}
    claims: list[ClaimOut] = []


class StoryDetail(BaseModel):
    story: StoryCard
    coverage: list[ArticleCoverage]


class Outlet(BaseModel):
    id: str
    slug: str
    name: str
    domain: str
    languages: list[str]


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class PushSubscription(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: PushKeys


class PushSubscribe(BaseModel):
    subscription: PushSubscription
    topics: list[str] = Field(description="e.g. ['ac:UP-173', 'district:UP-162']")
    lang: Literal["en", "hi"] = "en"


class PushUnsubscribe(BaseModel):
    endpoint: str
    topics: list[str] | None = Field(default=None, description="Omit to remove the subscription entirely")


# ---------------------------------------------------------------- admin


class ReviewItem(BaseModel):
    analysis_id: str
    article_id: str
    title: str | None
    outlet: str | None
    model: str
    node_id: str | None
    confidence: float | None
    created_at: datetime
    escalated: bool = False


class StanceDecision(BaseModel):
    party_id: str
    score: int = Field(ge=-2, le=2)
    reasoning: str | None = None


class SpanDecision(BaseModel):
    span_id: str
    accepted: bool


class ReviewAction(BaseModel):
    action: Literal["approve", "reject"]
    note: str | None = None
    stances: list[StanceDecision] = []
    spans: list[SpanDecision] = []


class ClaimUpdate(BaseModel):
    verdict: Verdict | None = None
    verdict_explanation: str | None = None
    status: Literal["draft", "approved", "rejected"] | None = None


class ClaimDecision(BaseModel):
    """Editor decision that resumes a paused fact-check run."""

    approve: bool = True
    verdict: Verdict | None = Field(default=None, description="Override the suggested verdict")
    explanation: str | None = None


class PublishStory(BaseModel):
    neutral_title: str | None = None


class LlmNodeStatus(BaseModel):
    id: str
    kind: str
    healthy: bool
    enabled: bool
    privacy_ok: bool
    daily_request_quota: int | None
    requests_today: int
    latency_p50_ms: int | None
    last_heartbeat_at: datetime | None
    base_url: str = ""
    effective_url: str = Field(default="", description="URL the router really uses (OLLAMA_NODES in .env wins)")
    url_from_env: bool = False
    notes: str | None = None


class ModelRouteOut(BaseModel):
    id: str
    stage: str
    node_id: str
    model: str
    priority: int
    params: dict[str, object]
    is_paid: bool
    context_window: int | None
    pinned: bool
    active: bool
    quality: float | None = None


class LlmStatus(BaseModel):
    mode: RoutingMode
    paid_cap_usd: float
    paid_spent_today_usd: float
    nodes: list[LlmNodeStatus]
    routes: list[ModelRouteOut]


class ModeUpdate(BaseModel):
    mode: RoutingMode
    paid_cap_usd: float | None = Field(default=None, ge=0)


class RouteUpsert(BaseModel):
    stage: str
    node_id: str
    model: str
    priority: int = 100
    params: dict[str, object] = {}
    is_paid: bool = False
    context_window: int | None = None
    pinned: bool = False
    active: bool = True


class RunRequest(BaseModel):
    article_id: str
    models: list[str] = Field(default_factory=list, description="Empty = let the smart router choose")
    node: str | None = None


class OpenRouterModel(BaseModel):
    id: str
    name: str
    context_length: int | None
    prompt_price_per_mtok: float | None
    completion_price_per_mtok: float | None
    is_free: bool


class ClaudeModel(BaseModel):
    id: str
    name: str
    context_length: int | None
    max_output_tokens: int | None
    prompt_price_per_mtok: float | None = Field(description="Known list price; null = enter it in the admin")
    completion_price_per_mtok: float | None


class OllamaNodeUpsert(BaseModel):
    """An Ollama server on another machine in the LAN."""

    id: str = Field(description="Short name, e.g. 'gpu-pc' (lowercase letters, digits, - and _)")
    address: str = Field(description="IP or hostname, optionally with port: 192.168.1.50 or 192.168.1.50:11434")
    privacy_ok: bool = Field(default=True, description="May receive internal/admin text (true for your own machines)")
    enabled: bool = True
    notes: str | None = None


class NodeToggle(BaseModel):
    enabled: bool


class OllamaProbe(BaseModel):
    address: str


class OllamaModelInfo(BaseModel):
    name: str
    size_bytes: int | None
    parameter_size: str | None
    quantization: str | None
    family: str | None
    is_embedding: bool


class OllamaServerInfo(BaseModel):
    base_url: str
    version: str | None
    latency_ms: int
    models: list[OllamaModelInfo]


class LoaderRunOut(BaseModel):
    loader: str
    started_at: datetime
    finished_at: datetime | None
    ok: bool | None
    rows_written: int | None
    unmatched: list[str]
    message: str | None
    source: str | None


class PipelineHealth(BaseModel):
    loader_runs: list[LoaderRunOut] = []
    articles_by_status: dict[str, int]
    failing_feeds: list[dict[str, object]]
    jobs_by_queue_status: dict[str, int]
    llm_calls_today: dict[str, int]
