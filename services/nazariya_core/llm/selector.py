"""Smart route selection — pure functions, no I/O, fully unit-tested.

1. Filter eligible routes (stage, health, quota, privacy, context window, paid cap, mode, on-demand overrides).
2. Score each: quality for the stage (weighted up for hard items) − latency − quota pressure (+ local bonus for easy items).
3. Return candidates best-first; the client tries them in order (fallback chain).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from .types import Candidate, Mode, Node, NoRouteError, Route, RouteRequest, RoutingSettings

DEFAULT_QUALITY = 0.5
_DEFAULT_LATENCY_MS = {"ollama_local": 4000, "ollama_cloud": 2500, "openrouter": 3000, "gemini": 2000, "openai_compat": 3000,
                       "anthropic": 4000}

_MODE_MULTIPLIERS: dict[Mode, dict[str, float]] = {
    "quality":    {"quality": 2.0, "latency": 0.3, "quota": 0.3, "local_bonus": 0.0},
    "balanced":   {"quality": 1.0, "latency": 1.0, "quota": 1.0, "local_bonus": 0.1},
    "save_quota": {"quality": 0.7, "latency": 0.5, "quota": 2.5, "local_bonus": 0.3},
    "local_only": {"quality": 1.0, "latency": 1.0, "quota": 0.0, "local_bonus": 0.0},
}


def eligibility_problem(route: Route, node: Node | None, req: RouteRequest, settings: RoutingSettings) -> str | None:
    """Return why a route can't serve this request, or None if it can."""
    mode = req.mode or settings.mode
    if not route.active:
        return "route inactive"
    if route.stage != req.stage:
        return "wrong stage"
    if node is None:
        return "node missing"
    if not node.enabled:
        return "node disabled"
    if not node.healthy:
        return "node unhealthy"
    if req.force_node and node.id != req.force_node:
        return "not the forced node"
    if req.force_model and route.model != req.force_model:
        return "not the forced model"
    if route.model in req.exclude_models:
        return "excluded (already tried)"
    if req.privacy != "public" and not node.privacy_ok:
        return f"privacy: node not allowed to see {req.privacy} text"
    if mode == "local_only" and not node.is_local:
        return "mode local_only"
    if node.quota_left == 0:
        return "daily quota exhausted"
    if route.context_window and req.input_tokens and req.input_tokens * 1.2 + 1024 > route.context_window:
        return "input too long for context window"
    if route.is_paid or node.kind == "anthropic":  # Claude is always paid, whatever the route row says
        # An explicit on-demand pick of a paid model is still subject to the cap.
        if mode in ("save_quota", "local_only") and not req.force_model:
            return f"paid routes off in mode {mode}"
        if settings.paid_spent_today_usd >= settings.paid_cap_usd:
            return "paid cap reached (cap is $%.2f)" % settings.paid_cap_usd
    return None


def score_route(
    route: Route, node: Node, req: RouteRequest, settings: RoutingSettings, quality: float
) -> tuple[float, str]:
    mode = req.mode or settings.mode
    m = _MODE_MULTIPLIERS[mode]
    w = settings.weights
    d = min(1.0, max(0.0, req.difficulty))

    latency_ms = node.latency_p50_ms or _DEFAULT_LATENCY_MS.get(node.kind, 3000)
    latency = min(1.0, latency_ms / 10_000)
    if node.daily_request_quota:
        quota_pressure = node.requests_today / node.daily_request_quota
    else:
        quota_pressure = 0.0

    # Hard items weight quality up to 1.5x; easy items weight it down to 0.5x and favour local/fast.
    q_weight = w.get("quality", 1.0) * m["quality"] * (0.5 + d)
    l_weight = w.get("latency", 0.2) * m["latency"] * (1.5 - d)
    p_weight = w.get("quota", 0.5) * m["quota"]
    local_bonus = m["local_bonus"] * (1.0 - d) if node.is_local else 0.0

    score = q_weight * quality - l_weight * latency - p_weight * quota_pressure + local_bonus - route.priority * 1e-4
    reason = (
        f"mode={mode} diff={d:.2f} q={quality:.2f} lat={latency:.2f} quota={quota_pressure:.2f}"
        f" local_bonus={local_bonus:.2f} score={score:.3f}"
    )
    return score, reason


def select_candidates(
    req: RouteRequest,
    routes: Iterable[Route],
    nodes: Mapping[str, Node],
    quality: Mapping[tuple[str, str], float],
    settings: RoutingSettings,
) -> list[Candidate]:
    eligible: list[Candidate] = []
    rejections: dict[str, str] = {}
    for route in routes:
        if route.stage != req.stage:
            continue
        node = nodes.get(route.node_id)
        problem = eligibility_problem(route, node, req, settings)
        key = f"{route.node_id}/{route.model}"
        if problem:
            rejections[key] = problem
            continue
        assert node is not None
        q = quality.get((route.stage, route.model), DEFAULT_QUALITY)
        score, reason = score_route(route, node, req, settings, q)
        if req.force_model or req.force_node:
            reason = "on-demand override; " + reason
        eligible.append(Candidate(route=route, node=node, score=score, reason=reason))

    if not eligible:
        raise NoRouteError(req.stage, rejections)

    # Pinned routes always go first (admin "pin a model per stage"); the rest remain as fallbacks.
    eligible.sort(key=lambda c: (not c.route.pinned, -c.score, c.route.priority))
    return eligible


def escalation_candidates(
    req: RouteRequest,
    routes: Iterable[Route],
    nodes: Mapping[str, Node],
    quality: Mapping[tuple[str, str], float],
    settings: RoutingSettings,
    *,
    already_used: set[str],
) -> list[Candidate]:
    """Best-quality routes not yet used — for re-running items that failed validation or had low confidence."""
    esc_req = RouteRequest(
        stage=req.stage,
        privacy=req.privacy,
        input_tokens=req.input_tokens,
        difficulty=1.0,
        mode="quality" if (req.mode or settings.mode) != "local_only" else "local_only",
        exclude_models=frozenset(already_used) | req.exclude_models,
    )
    cands = select_candidates(esc_req, routes, nodes, quality, settings)
    return sorted(cands, key=lambda c: -quality.get((c.route.stage, c.route.model), DEFAULT_QUALITY))


def estimate_tokens(text: str) -> int:
    """Rough token estimate; Devanagari text tokenises ~2-3x denser than English."""
    deva = sum(1 for ch in text if "ऀ" <= ch <= "ॿ")
    return int((len(text) - deva) / 4 + deva / 1.5) + 1
