import base64
import json
import re

import pytest

from nazariya_core.factcheck.logic import (
    Evidence,
    apply_evidence_guard,
    choose_route,
    legal_refs,
    normalise_rating,
    rank_evidence,
    token_overlap,
)
from nazariya_core.geo_match import DistrictResolver
from nazariya_core.legal import chunk_legal_text
from nazariya_core.push import endpoint_allowed, generate_vapid_keys, valid_topics
from nazariya_worker.loaders.common import LoaderError, find_col, parse_text, to_number
from nazariya_worker.loaders.jjm import parse_jjm
from nazariya_worker.loaders.mospi import extract_value, find_code, latest_year
from nazariya_worker.loaders.ncrb import parse_ncrb
from nazariya_worker.loaders.pmgsy import line_length_km, parse_pmgsy
from nazariya_worker.stages.gnews import (
    article_id,
    build_batch_payload,
    decode_legacy,
    is_gnews_url,
    parse_batch_response,
    parse_signature,
)

DISTRICTS = {"Lucknow": "d-lko", "Prayagraj": "d-pry", "Kanpur Nagar": "d-knp", "Kheri": "d-khr", "Agra": "d-agr"}


def resolver():
    return DistrictResolver(DISTRICTS)


# ---------------------------------------------------------------- fact-check logic


@pytest.mark.parametrize(
    "rating,expected",
    [("False", "false"), ("Partly False", "misleading"), ("Missing Context", "misleading"), ("Mostly True", "mostly_true"),
     ("Not true", "false"), ("फर्जी", "false"), ("True", "true"), ("Unproven", "unverifiable"), ("", None)],
)
def test_rating_normalisation(rating, expected):
    assert normalise_rating(rating) == expected


def test_route_prefers_strong_existing_factcheck():
    hit = Evidence(kind="factcheck", title="BOOM", snippet="x", rating="False", relevance=0.8)
    weak = Evidence(kind="factcheck", title="BOOM", snippet="x", rating="False", relevance=0.2)
    assert choose_route("event", [hit]) == "judge"
    assert choose_route("statistic", [weak]) == "stats"
    assert choose_route("legal", []) == "legal"
    assert choose_route("quote", []) == "corpus"


def test_evidence_guard_forces_unverifiable_without_citations():
    d = apply_evidence_guard("false", "Because I know.", [], 0.9, 3)
    assert d.verdict == "unverifiable" and d.guarded and d.confidence <= 0.3
    d2 = apply_evidence_guard("false", "Per [2].", [2, 9], 0.8, 3)
    assert d2.verdict == "false" and d2.evidence_positions == [2]  # out-of-range citation dropped


def test_legal_refs():
    assert legal_refs("Under Article 370 and Section 153A IPC; धारा 144 लागू") == ["Article 370", "Section 153A", "Section 144"]


def test_rank_evidence_puts_factchecks_first_and_dedupes():
    items = [
        Evidence(kind="web", title="a", snippet="", source_url="u1", relevance=0.9),
        Evidence(kind="factcheck", title="b", snippet="", source_url="u2", relevance=0.5),
        Evidence(kind="web", title="c", snippet="", source_url="u1", relevance=0.8),
    ]
    ranked = rank_evidence(items)
    assert [e.title for e in ranked] == ["b", "a"]


def test_token_overlap():
    assert token_overlap("UP unemployment rate fell to 3%", "Unemployment rate in UP fell") > 0.5


def test_legal_chunker_splits_articles_and_keeps_subclauses_inside():
    text = (
        "21. Protection of life and personal liberty.—No person shall be deprived.\n"
        "21A. Right to education.—The State shall provide.\n"
        "22. Protection against arrest.—(1) No person who is arrested.\n"
        "2. Nothing in clause (1) shall apply.\n"
        "23. Prohibition of traffic in human beings.—Traffic is prohibited.\n"
    )
    refs = [c.ref for c in chunk_legal_text(text, "constitution")]
    assert refs == ["Article 21", "Article 21A", "Article 22", "Article 23"]
    assert "Nothing in clause" in chunk_legal_text(text, "constitution")[2].text


# ---------------------------------------------------------------- geo matching


def test_district_resolver_renames_police_units_and_skips_totals():
    r = resolver()
    assert r.resolve("Allahabad") == "d-pry"
    assert r.resolve("Lakhimpur Kheri") == "d-khr"
    assert r.resolve("Lucknow Commissionerate") == "d-lko"
    assert r.resolve("Kanpur Commr.") == "d-knp"
    assert r.resolve("GRP") is None and "GRP" in r.report.skipped
    assert r.resolve("Atlantis") is None and "Atlantis" in r.report.unmatched


# ---------------------------------------------------------------- loaders


def test_parse_text_csv_json_geojson_and_datagov():
    rows, feats = parse_text("District Name,Total Households\nLucknow,100\n", "x.csv")
    assert rows == [{"district_name": "Lucknow", "total_households": "100"}] and feats is None
    rows, _ = parse_text(json.dumps({"records": [{"State/UT": "Uttar Pradesh"}]}))
    assert rows[0]["state_ut"] == "Uttar Pradesh"
    rows, feats = parse_text(json.dumps({"type": "FeatureCollection", "features": [{"properties": {"A B": 1}, "geometry": None}]}))
    assert rows == [{"a_b": 1}] and len(feats) == 1


def test_find_col_and_numbers():
    assert find_col(["state_ut", "total_cognizable_ipc_crimes_2022"], ["total_cognizable_ipc_crimes"]) == "total_cognizable_ipc_crimes_2022"
    with pytest.raises(LoaderError):
        find_col(["a"], ["district"])
    assert to_number("1,23,456") == 123456 and to_number("NA") is None and to_number("12.5%") == 12.5


def test_parse_ncrb_sums_commissionerates_and_picks_latest_year():
    rows = [
        {"state_ut": "Uttar Pradesh", "district": "Lucknow", "year": "2022", "murder": "80", "total_cognizable_ipc_crimes": "9000"},
        {"state_ut": "Uttar Pradesh", "district": "Lucknow Commissionerate", "year": "2022", "murder": "20", "total_cognizable_ipc_crimes": "1000"},
        {"state_ut": "Uttar Pradesh", "district": "Allahabad", "year": "2022", "murder": "30", "total_cognizable_ipc_crimes": "5000"},
        {"state_ut": "Uttar Pradesh", "district": "GRP", "year": "2022", "murder": "1", "total_cognizable_ipc_crimes": "50"},
        {"state_ut": "Uttar Pradesh", "district": "Lucknow", "year": "2021", "murder": "70", "total_cognizable_ipc_crimes": "8000"},
        {"state_ut": "Bihar", "district": "Patna", "year": "2022", "murder": "99", "total_cognizable_ipc_crimes": "7000"},
    ]
    p = parse_ncrb(rows, resolver())
    assert p.year == "2022"
    assert p.totals == {"d-lko": 10000.0, "d-pry": 5000.0}
    assert p.heads["d-lko"]["murder"] == 100.0
    assert p.state_total == 15000.0


def test_parse_jjm_computes_percentage_and_weighted_state_coverage():
    rows = [
        {"district_name": "Lucknow", "total_households": "1000", "households_with_tap_water_connections": "900"},
        {"district_name": "Agra", "total_households": "3000", "households_with_tap_water_connections": "1500"},
    ]
    p = parse_jjm(rows, resolver(), period="2026-09")
    assert p.coverage_pct == {"d-lko": 90.0, "d-agr": 50.0}
    assert p.state_coverage() == 60.0  # 2400 / 4000, not the mean of 90 and 50


def test_parse_pmgsy_counts_only_completed_and_measures_geometry():
    line = {"type": "LineString", "coordinates": [[80.9, 26.8], [80.9, 26.9]]}  # ~11.1 km
    assert 11.0 < line_length_km(line) < 11.2
    feats = [{"geometry": line}, {"geometry": line}, {"geometry": line}]
    rows = [
        {"district_name": "Lucknow", "status": "Completed"},
        {"district_name": "Lucknow", "status": "In progress"},
        {"district_name": "Agra", "status": "Completed", "length_km": "2.5"},
    ]
    p = parse_pmgsy(rows, feats, resolver(), period="p", keep_features=True)
    assert p.roads_completed == {"d-lko": 1, "d-agr": 1}
    assert 11.0 < p.km_completed["d-lko"] < 11.2 and len(p.features_for_tiles) == 2


def test_mospi_metadata_helpers():
    meta = {"states": [{"state_code": 9, "name": "Uttar Pradesh"}, {"state_code": 99, "name": "All India"}],
            "years": [{"name": "2022-23"}, {"name": "2023-24"}],
            "gender": [{"gender_code": 3, "name": "Person"}]}
    assert find_code(meta, "state_code", re.compile(r"^uttar pradesh$", re.I)) == 9
    assert find_code(meta, "state_code", re.compile(r"all india", re.I)) == 99
    assert latest_year(meta) == "2023-24"
    assert extract_value({"data": [{"value": "3.2"}]}) == 3.2


# ---------------------------------------------------------------- Google News


def _legacy_id(url: str) -> str:
    raw = b"\x08\x13\x22" + bytes([len(url)]) + url.encode() + b"\xd2\x01\x00"
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_gnews_legacy_decode_and_ids():
    real = "https://www.thehindu.com/news/national/some-story/article123.ece"
    link = f"https://news.google.com/rss/articles/{_legacy_id(real)}?oc=5"
    assert is_gnews_url(link) and not is_gnews_url(real)
    assert decode_legacy(article_id(link)) == real
    assert decode_legacy("AU_yqLnotbase64") is None


def test_gnews_new_style_helpers():
    sg, ts = parse_signature('<c-wiz><div jscontroller="x" data-n-a-sg="SIG123" data-n-a-ts="1727000000"></div></c-wiz>')
    assert (sg, ts) == ("SIG123", "1727000000")
    payload = build_batch_payload("CBMiabc", ts, sg)
    assert payload.startswith("f.req=") and "garturlreq" in payload.replace("%22", '"')
    inner = json.dumps(["garturlres", "https://example.com/a", 1])
    response = ")]}'\n\n" + json.dumps([["wrb.fr", "Fbv4je", inner, None, None, None, "generic"]])
    assert parse_batch_response(response) == "https://example.com/a"


# ---------------------------------------------------------------- push


def test_push_endpoint_allowlist_and_topics():
    assert endpoint_allowed("https://fcm.googleapis.com/fcm/send/x")
    assert endpoint_allowed("https://web.push.apple.com/abc")
    assert not endpoint_allowed("https://192.168.1.10/push")
    assert not endpoint_allowed("https://evil.example/fcm.googleapis.com")
    assert valid_topics(["ac:UP-173", "nope", "district:162", "ac:UP-173"]) == ["ac:UP-173", "district:162"]


def test_vapid_keys_shape():
    pub, priv = generate_vapid_keys()
    assert len(base64.urlsafe_b64decode(pub + "==")) == 65 and len(base64.urlsafe_b64decode(priv + "=")) == 32
