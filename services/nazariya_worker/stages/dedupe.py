"""Near-duplicate detection over MinHash signatures (pure)."""

from __future__ import annotations

from dataclasses import dataclass

from nazariya_core.text import minhash_similarity

SAME_OUTLET_THRESHOLD = 0.85   # re-published / edited copy of the same story
SYNDICATED_THRESHOLD = 0.9     # agency copy (PTI/IANS/ANI) carried by another outlet


@dataclass(frozen=True)
class Prior:
    article_id: str
    outlet_id: str | None
    minhash: list[int]


def find_duplicate(outlet_id: str | None, signature: list[int], priors: list[Prior]) -> tuple[str, float] | None:
    """Return (duplicate_of_id, similarity) if this article repeats an earlier one.

    Cross-outlet syndicated copies are flagged too — they still count toward coverage, but aren't
    re-analysed (the framing is the agency's, not the outlet's).
    """
    best: tuple[str, float] | None = None
    for p in priors:
        sim = minhash_similarity(signature, p.minhash)
        threshold = SAME_OUTLET_THRESHOLD if p.outlet_id == outlet_id else SYNDICATED_THRESHOLD
        if sim >= threshold and (best is None or sim > best[1]):
            best = (p.article_id, sim)
    return best
