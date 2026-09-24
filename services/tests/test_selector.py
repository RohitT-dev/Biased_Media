import pytest

from nazariya_core.llm import NoRouteError, Node, Route, RouteRequest, RoutingSettings, select_candidates
from nazariya_core.llm.selector import escalation_candidates, estimate_tokens

NODES = {
    "gtx": Node("gtx", "ollama_local", "http://gtx/v1", privacy_ok=True, latency_p50_ms=5000),
    "ollama-cloud": Node("ollama-cloud", "ollama_cloud", "https://ollama.com/v1", privacy_ok=True, latency_p50_ms=2000),
    "openrouter": Node("openrouter", "openrouter", "https://openrouter.ai/api/v1", daily_request_quota=1000,
                       requests_today=100, latency_p50_ms=3000),
    "gemini": Node("gemini", "gemini", "https://g/v1", daily_request_quota=500, requests_today=0, latency_p50_ms=1500),
}

ROUTES = [
    Route("r1", "analyse", "openrouter", "llama-70b:free", priority=10, context_window=65536),
    Route("r2", "analyse", "gemini", "gemini-flash", priority=20, context_window=1_000_000),
    Route("r3", "analyse", "ollama-cloud", "gpt-oss:120b", priority=30, context_window=131072),
    Route("r4", "analyse", "gtx", "qwen3:4b", priority=40, context_window=32768),
    Route("r5", "analyse", "openrouter", "openrouter/auto", priority=90, is_paid=True, context_window=128000),
    Route("r6", "triage", "gtx", "qwen3:4b", priority=10),
]

QUALITY = {
    ("analyse", "llama-70b:free"): 0.70,
    ("analyse", "gemini-flash"): 0.80,
    ("analyse", "gpt-oss:120b"): 0.75,
    ("analyse", "qwen3:4b"): 0.40,
}


def models(cands):
    return [c.route.model for c in cands]


def test_hard_items_prefer_highest_quality():
    cands = select_candidates(RouteRequest("analyse", difficulty=1.0), ROUTES, NODES, QUALITY, RoutingSettings())
    assert cands[0].route.model == "gemini-flash"
    assert "openrouter/auto" not in models(cands)  # paid route excluded: cap is $0


def test_easy_items_can_prefer_local_in_save_quota_mode():
    cands = select_candidates(
        RouteRequest("analyse", difficulty=0.0), ROUTES, NODES, QUALITY, RoutingSettings(mode="save_quota")
    )
    assert cands[0].node.id in ("gtx", "ollama-cloud")


def test_local_only_mode_uses_only_local_nodes():
    cands = select_candidates(RouteRequest("analyse"), ROUTES, NODES, QUALITY, RoutingSettings(mode="local_only"))
    assert {c.node.id for c in cands} == {"gtx"}


def test_privacy_admin_text_never_goes_to_free_tiers():
    cands = select_candidates(RouteRequest("analyse", privacy="admin"), ROUTES, NODES, QUALITY, RoutingSettings())
    assert {c.node.id for c in cands} <= {"gtx", "ollama-cloud"}


def test_exhausted_quota_is_skipped():
    nodes = {**NODES, "gemini": Node("gemini", "gemini", "https://g/v1", daily_request_quota=500, requests_today=500)}
    cands = select_candidates(RouteRequest("analyse", difficulty=1.0), ROUTES, nodes, QUALITY, RoutingSettings())
    assert "gemini-flash" not in models(cands)


def test_unhealthy_node_is_skipped():
    nodes = {**NODES, "ollama-cloud": Node("ollama-cloud", "ollama_cloud", "x", healthy=False)}
    cands = select_candidates(RouteRequest("analyse"), ROUTES, nodes, QUALITY, RoutingSettings())
    assert "gpt-oss:120b" not in models(cands)


def test_context_window_filter():
    cands = select_candidates(RouteRequest("analyse", input_tokens=40_000), ROUTES, NODES, QUALITY, RoutingSettings())
    assert "qwen3:4b" not in models(cands)


def test_paid_route_allowed_under_cap():
    s = RoutingSettings(paid_cap_usd=1.0, paid_spent_today_usd=0.2)
    cands = select_candidates(RouteRequest("analyse"), ROUTES, NODES, QUALITY, s)
    assert "openrouter/auto" in models(cands)


def test_paid_route_blocked_when_cap_reached_even_if_forced():
    s = RoutingSettings(paid_cap_usd=1.0, paid_spent_today_usd=1.0)
    with pytest.raises(NoRouteError) as e:
        select_candidates(RouteRequest("analyse", force_model="openrouter/auto"), ROUTES, NODES, QUALITY, s)
    assert "paid cap" in str(e.value)


def test_force_model_on_demand():
    cands = select_candidates(RouteRequest("analyse", force_model="qwen3:4b"), ROUTES, NODES, QUALITY, RoutingSettings())
    assert models(cands) == ["qwen3:4b"]
    assert cands[0].reason.startswith("on-demand override")


def test_pinned_route_goes_first():
    routes = [*ROUTES[:3], Route("r4p", "analyse", "gtx", "qwen3:4b", priority=40, pinned=True, context_window=32768)]
    cands = select_candidates(RouteRequest("analyse", difficulty=1.0), routes, NODES, QUALITY, RoutingSettings())
    assert cands[0].route.pinned


def test_no_routes_raises_with_reasons():
    with pytest.raises(NoRouteError) as e:
        select_candidates(RouteRequest("factcheck_judge"), ROUTES, NODES, QUALITY, RoutingSettings())
    assert "factcheck_judge" in str(e.value)


def test_escalation_skips_used_models_and_orders_by_quality():
    cands = escalation_candidates(
        RouteRequest("analyse"), ROUTES, NODES, QUALITY, RoutingSettings(), already_used={"gemini-flash"}
    )
    assert models(cands)[0] == "gpt-oss:120b"
    assert "gemini-flash" not in models(cands)


def test_token_estimate_counts_devanagari_denser():
    assert estimate_tokens("उत्तर प्रदेश" * 10) > estimate_tokens("Uttar Pradesh" * 10)
