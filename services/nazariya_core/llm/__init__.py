"""Smart LLM router: one OpenAI-compatible client for Ollama (local + cloud), OpenRouter and Gemini,
plus a native Messages API transport for Claude (`anthropic.py`)."""

from .difficulty import estimate_difficulty
from .selector import escalation_candidates, estimate_tokens, select_candidates
from .types import Candidate, Node, NoRouteError, Route, RouteRequest, RoutingSettings

__all__ = [
    "Candidate",
    "Node",
    "NoRouteError",
    "Route",
    "RouteRequest",
    "RoutingSettings",
    "escalation_candidates",
    "estimate_difficulty",
    "estimate_tokens",
    "select_candidates",
]
