"""URL normalisation so the same article found via RSS, Google News and GDELT dedupes to one row."""

from __future__ import annotations

import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query params that never change the article content.
_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_", "ref", "ito", "cmp", "icid", "_ga")
_TRACKING_EXACT = {"amp", "outputType", "from", "src", "source", "share", "s", "ocid"}


def normalize_url(url: str) -> str:
    """Lower-case scheme/host, drop fragments, tracking params, default ports, trailing slash and AMP suffixes."""
    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m.") or host.startswith("amp."):
        host = host.split(".", 1)[1]
    port = parts.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"

    path = parts.path or "/"
    for suffix in ("/amp", "/amp/", ".amp"):
        if path.endswith(suffix):
            path = path[: -len(suffix)] or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]

    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith(_TRACKING_PREFIXES) and k not in _TRACKING_EXACT
    ]
    query.sort()
    return urlunsplit(("https" if scheme in ("http", "https") else scheme, netloc, path, urlencode(query), ""))


def url_hash(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()


def domain_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host
