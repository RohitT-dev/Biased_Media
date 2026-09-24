import pytest

from nazariya_core.llm.difficulty import estimate_difficulty
from nazariya_core.llm.transport import build_chat_body, extract_json
from nazariya_core.llm.types import Node, Route
from nazariya_core.matching import Gazetteer, GeoName, PartyMatcher, PartyName
from nazariya_core.net import BlockedURLError, check_url_shape, is_public_ip
from nazariya_core.schemas import ArticleAnalysis, locate_quote
from nazariya_core.text import excerpt, guess_lang, minhash, minhash_similarity
from nazariya_core.urls import normalize_url, url_hash
from nazariya_worker.stages.dedupe import Prior, find_duplicate

# ---------------------------------------------------------------- urls


def test_normalize_strips_tracking_and_amp():
    a = "https://www.example.com/news/story-1/amp/?utm_source=x&id=5#top"
    b = "http://example.com/news/story-1?id=5"
    assert normalize_url(a) == normalize_url(b) == "https://example.com/news/story-1?id=5"
    assert url_hash(a) == url_hash(b)


# ---------------------------------------------------------------- SSRF guard


@pytest.mark.parametrize("ip", ["10.0.0.5", "192.168.1.50", "127.0.0.1", "169.254.169.254", "100.100.1.1", "::1", "::ffff:192.168.1.1"])
def test_private_ips_blocked(ip):
    assert not is_public_ip(ip)


def test_public_ip_allowed():
    assert is_public_ip("8.8.8.8")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.com/a", "http://user:pw@x.com/", "http://x.com:6379/"])
def test_bad_url_shapes(url):
    with pytest.raises(BlockedURLError):
        check_url_shape(url)


# ---------------------------------------------------------------- text + dedupe


def test_lang_guess():
    assert guess_lang("लखनऊ में आज बारिश हुई और सड़कें जलमग्न हो गईं") == "hi"
    assert guess_lang("Heavy rain in Lucknow flooded roads today") == "en"


def test_excerpt_is_short_and_word_bounded():
    e = excerpt("word " * 200, limit=50)
    assert len(e) <= 51 and e.endswith("…")


def test_minhash_near_duplicates():
    base = "The Uttar Pradesh government announced a new expressway project connecting Lucknow and Gorakhpur " * 3
    edited = base.replace("announced", "unveiled")
    other = "A cricket match in Kanpur ended in a draw after rain interrupted play on the final day " * 3
    s1, s2, s3 = minhash(base), minhash(edited), minhash(other)
    assert minhash_similarity(s1, s2) > minhash_similarity(s1, s3)
    assert minhash_similarity(s1, s1) == 1.0


def test_find_duplicate_prefers_same_outlet_threshold():
    sig = minhash("identical text " * 50)
    priors = [Prior("a1", "o1", sig), Prior("a2", "o2", minhash("something else entirely " * 50))]
    assert find_duplicate("o1", sig, priors) == ("a1", 1.0)
    assert find_duplicate("o3", minhash("unrelated " * 50), priors) is None


# ---------------------------------------------------------------- matching


def test_gazetteer_hindi_and_english():
    g = Gazetteer([GeoName("d1", "district", ("Lucknow", "लखनऊ")), GeoName("d2", "district", ("Agra", "आगरा"))])
    hits = dict(g.match("लखनऊ: Heavy rain today. Later, officials in Agra also reported flooding."))
    assert hits["d1"] == 0.9 and hits["d2"] == 0.9
    assert g.match("Agrarian reforms") == []  # no partial-word matches


def test_party_matcher():
    m = PartyMatcher([
        PartyName("p1", "sp", ("Samajwadi Party", "SP", "सपा")),
        PartyName("p2", "bjp", ("Bharatiya Janata Party", "BJP", "भाजपा")),
    ])
    assert m.resolve("sp").slug == "sp"
    assert m.resolve("the BJP").slug == "bjp"
    assert m.resolve("Shiv Sena") is None
    assert set(m.mentioned_in("भाजपा और सपा के बीच")) == {"sp", "bjp"}


# ---------------------------------------------------------------- LLM plumbing


def test_extract_json_tolerates_fences_and_prose():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here it is: {"a": 2} hope that helps') == {"a": 2}


def test_openrouter_params_only_sent_to_openrouter():
    route = Route("r", "analyse", "x", "m", params={"temperature": 0, "provider": {"sort": "price"}})
    orn = Node("openrouter", "openrouter", "https://openrouter.ai/api/v1")
    oll = Node("gtx", "ollama_local", "http://gtx/v1")
    msgs = [{"role": "user", "content": "hi"}]
    body_or = build_chat_body(orn, route, msgs, {"type": "object"})
    body_ol = build_chat_body(oll, route, msgs, {"type": "object"})
    assert body_or["provider"] == {"sort": "price"} and body_or["usage"] == {"include": True}
    assert "provider" not in body_ol and body_ol["temperature"] == 0
    assert body_ol["response_format"]["type"] == "json_schema"
    assert build_chat_body(oll, route, msgs, {}, json_object_only=True)["response_format"] == {"type": "json_object"}


def test_analysis_schema_validates_and_bounds_scores():
    ok = ArticleAnalysis.model_validate({
        "stances": [{"party": "BJP", "score": 1, "reasoning": "r", "evidence_quotes": []}],
        "propaganda": [{"technique": "loaded_language", "quote": "x", "explanation": "y"}],
        "claims": [{"text": "c", "type": "statistic", "checkworthiness": 0.8}],
        "confidence": 0.7,
    })
    assert ok.stances[0].score == 1
    with pytest.raises(Exception):
        ArticleAnalysis.model_validate({"stances": [{"party": "X", "score": 5, "reasoning": "r"}], "confidence": 0.5})


def test_locate_quote_rejects_hallucinated_spans():
    body = "The minister called the protest 'anti-national' during the rally."
    assert locate_quote(body, "'anti-national'") is not None
    assert locate_quote(body, "traitors of the nation") is None


def test_difficulty_increases_with_contention():
    easy = estimate_difficulty(text_len=2000, lang="en")
    hard = estimate_difficulty(text_len=2000, lang="hi", parties_mentioned=3, outlet_count=8, contentious=True)
    assert 0 <= easy < hard <= 1
