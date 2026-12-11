from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Privacy = Literal["public", "internal", "admin"]
Mode = Literal["quality", "balanced", "save_quota", "local_only"]
NodeKind = Literal["ollama_local", "ollama_cloud", "openrouter", "gemini", "openai_compat", "anthropic"]


@dataclass(frozen=True)
class Node:
    id: str
    kind: NodeKind
    base_url: str
    api_key_env: str | None = None
    privacy_ok: bool = False
    daily_request_quota: int | None = None
    requests_today: int = 0
    healthy: bool = True
    enabled: bool = True
    latency_p50_ms: int | None = None

    @property
    def is_local(self) -> bool:
        return self.kind == "ollama_local"

    @property
    def quota_left(self) -> int | None:
        if self.daily_request_quota is None:
            return None
        return max(0, self.daily_request_quota - self.requests_today)


@dataclass(frozen=True)
class Route:
    id: str
    stage: str
    node_id: str
    model: str
    priority: int = 100
    params: dict[str, Any] = field(default_factory=dict)
    is_paid: bool = False
    context_window: int | None = None
    pinned: bool = False
    active: bool = True


@dataclass(frozen=True)
class RoutingSettings:
    mode: Mode = "balanced"
    paid_cap_usd: float = 0.0
    paid_spent_today_usd: float = 0.0
    weights: dict[str, float] = field(default_factory=lambda: {"quality": 1.0, "latency": 0.2, "quota": 0.5})


@dataclass(frozen=True)
class RouteRequest:
    stage: str
    privacy: Privacy = "public"
    input_tokens: int = 0
    difficulty: float = 0.5          # 0 = trivial, 1 = hardest / most contentious
    force_model: str | None = None   # on-demand "Re-run with…"
    force_node: str | None = None
    mode: Mode | None = None         # per-call override of the global mode
    exclude_models: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Candidate:
    route: Route
    node: Node
    score: float
    reason: str


class NoRouteError(Exception):
    def __init__(self, stage: str, rejections: dict[str, str]) -> None:
        detail = "; ".join(f"{k}: {v}" for k, v in rejections.items()) or "no routes configured"
        super().__init__(f"no eligible route for stage {stage!r} ({detail})")
        self.stage = stage
        self.rejections = rejections
