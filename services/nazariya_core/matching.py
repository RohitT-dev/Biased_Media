"""Gazetteer geotagging and party-name matching (pure logic; callers load the lookup rows)."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class GeoName:
    geo_unit_id: str
    level: str
    names: tuple[str, ...]  # English + Hindi + aliases


@dataclass(frozen=True)
class PartyName:
    party_id: str
    slug: str
    names: tuple[str, ...]  # full names, abbreviation, aliases (EN + HI)


def _pattern(name: str) -> re.Pattern[str]:
    # Word boundaries don't work for Devanagari with \b; use look-arounds on letters instead.
    escaped = re.escape(name.strip())
    return re.compile(rf"(?<![\wऀ-ॿ]){escaped}(?![\wऀ-ॿ])", re.IGNORECASE)


class Gazetteer:
    def __init__(self, entries: list[GeoName]) -> None:
        self.entries = [(e, [_pattern(n) for n in e.names if len(n.strip()) >= 3]) for e in entries]

    def match(self, text: str, *, limit_chars: int = 4000) -> list[tuple[str, float]]:
        """Return (geo_unit_id, confidence). Mentions in the first 400 chars (title/dateline) score higher."""
        head, body = text[:400], text[:limit_chars]
        found: dict[str, float] = {}
        for entry, patterns in self.entries:
            for p in patterns:
                if p.search(head):
                    found[entry.geo_unit_id] = max(found.get(entry.geo_unit_id, 0), 0.9)
                elif p.search(body):
                    found[entry.geo_unit_id] = max(found.get(entry.geo_unit_id, 0), 0.6)
        return sorted(found.items(), key=lambda kv: -kv[1])


class PartyMatcher:
    def __init__(self, parties: list[PartyName]) -> None:
        self.parties = [(p, [_pattern(n) for n in p.names if n.strip()]) for p in parties]
        self.exact = {n.strip().lower(): p for p in parties for n in p.names}

    def resolve(self, name: str) -> PartyName | None:
        """Map a model-reported party name ('BJP', 'Samajwadi Party', 'सपा') to a party row."""
        key = name.strip().lower()
        if key in self.exact:
            return self.exact[key]
        for party, patterns in self.parties:
            if any(p.search(name) for p in patterns):
                return party
        return None

    def mentioned_in(self, text: str) -> list[str]:
        return [party.slug for party, patterns in self.parties if any(p.search(text) for p in patterns)]
