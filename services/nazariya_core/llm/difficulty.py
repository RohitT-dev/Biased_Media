"""Cheap, local difficulty estimate used by the router (0 = easy, 1 = hard/contentious)."""

from __future__ import annotations


def estimate_difficulty(
    *,
    text_len: int,
    lang: str,
    parties_mentioned: int = 0,
    outlet_count: int = 1,
    contentious: bool = False,
) -> float:
    score = 0.0
    score += min(0.25, text_len / 40_000)                 # long pieces are harder
    score += 0.15 if lang in ("hi", "mixed") else 0.0     # Hindi / code-mixed text
    score += min(0.25, parties_mentioned * 0.08)          # multi-party framing
    score += min(0.15, max(0, outlet_count - 1) * 0.03)   # widely covered stories get extra care
    score += 0.3 if contentious else 0.0                  # flagged by local triage
    return round(min(1.0, score), 3)
