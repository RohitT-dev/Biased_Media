"""Parse RSS/Atom (incl. Google News and PIB feeds) into normalised feed items."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, datetime

import feedparser

from nazariya_core.text import clean_whitespace
from nazariya_core.urls import domain_of


@dataclass(frozen=True)
class FeedItem:
    url: str
    title: str
    summary: str
    published_at: datetime | None
    source_domain: str | None  # Google News: the original publisher's domain


def _to_dt(struct: object) -> datetime | None:
    if not struct:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(struct), tz=UTC)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None


def _strip_html(s: str) -> str:
    import re

    return clean_whitespace(re.sub(r"<[^>]+>", " ", s or ""))


def parse_feed(xml_text: str, *, kind: str = "rss") -> list[FeedItem]:
    parsed = feedparser.parse(xml_text)
    items: list[FeedItem] = []
    for e in parsed.entries:
        link = e.get("link") or ""
        if not link.startswith(("http://", "https://")):
            continue
        title = _strip_html(e.get("title", ""))
        source_domain = None
        if kind == "gnews":
            # Google News titles end with " - Publisher"; the <source url> gives the publisher's site.
            src = e.get("source") or {}
            href = src.get("href") if isinstance(src, dict) else None
            source_domain = domain_of(href) if href else None
            if " - " in title:
                title = title.rsplit(" - ", 1)[0]
        items.append(
            FeedItem(
                url=link,
                title=title,
                summary=_strip_html(e.get("summary", ""))[:1000],
                published_at=_to_dt(e.get("published_parsed") or e.get("updated_parsed")),
                source_domain=source_domain,
            )
        )
    return items
