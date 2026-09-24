"""Article text extraction with trafilatura (best multilingual extractor for news pages)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import trafilatura


@dataclass(frozen=True)
class Extracted:
    title: str | None
    author: str | None
    published_at: datetime | None
    text: str
    canonical_url: str | None


class ExtractionEmpty(Exception):
    pass


def extract_article(html: str, url: str) -> Extracted:
    text = trafilatura.extract(
        html,
        url=url,
        include_comments=False,
        include_tables=False,
        favor_precision=True,
        deduplicate=True,
    )
    if not text or len(text) < 200:
        raise ExtractionEmpty("no article body found (JS-rendered or paywalled page?)")
    meta = trafilatura.extract_metadata(html, default_url=url)
    published = None
    if meta and meta.date:
        try:
            published = datetime.fromisoformat(meta.date).replace(tzinfo=UTC)
        except ValueError:
            published = None
    return Extracted(
        title=meta.title if meta else None,
        author=meta.author if meta else None,
        published_at=published,
        text=text,
        canonical_url=meta.url if meta and meta.url else None,
    )
