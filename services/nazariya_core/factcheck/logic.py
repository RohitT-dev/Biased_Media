"""Pure fact-check logic (no I/O): routing, rating normalisation, evidence guard, legal-reference extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Verdict = Literal["true", "mostly_true", "misleading", "false", "unverifiable"]
Route = Literal["judge", "stats", "legal", "corpus"]


@dataclass
class Evidence:
    kind: Literal["factcheck", "stat", "legal", "web"]
    title: str
    snippet: str
    source_url: str | None = None
    ref_id: str | None = None
    relevance: float = 0.0
    rating: str | None = None  # for fact-check hits: the publisher's textual rating

    def as_prompt_line(self, n: int) -> str:
        head = f"[{n}] ({self.kind}) {self.title}"
        if self.rating:
            head += f" — rating: {self.rating}"
        src = f"\n    source: {self.source_url}" if self.source_url else ""
        return f"{head}\n    {self.snippet[:700]}{src}"


@dataclass
class JudgeDecision:
    verdict: Verdict
    explanation: str
    evidence_positions: list[int] = field(default_factory=list)
    confidence: float = 0.0
    guarded: bool = False  # True when the evidence guard overrode the model


# Textual ratings used by IFCN fact-checkers in India (English + Hindi), mapped to our scale.
_RATING_PATTERNS: list[tuple[re.Pattern[str], Verdict]] = [
    (re.compile(r"\b(not\s+true|untrue|not\s+correct|not\s+accurate)\b|सच नहीं", re.I), "false"),
    (re.compile(r"\b(mostly|largely)\s+true\b|\bhalf[\s-]?true\b", re.I), "mostly_true"),
    (re.compile(r"\b(misleading|missing context|out of context|partly false|partially false|half[\s-]?false|"
                r"exaggerat|distort|cherry|satire|altered|edited|भ्रामक|आधा सच)", re.I), "misleading"),
    (re.compile(r"\b(false|fake|hoax|wrong|incorrect|fabricated|baseless|scam|फर्जी|झूठ|गलत|फेक)", re.I), "false"),
    (re.compile(r"\b(unverified|unproven|no evidence|unsubstantiated|inconclusive|अपुष्ट)", re.I), "unverifiable"),
    (re.compile(r"\b(true|correct|accurate|verified|सच|सही)\b", re.I), "true"),
]


def normalise_rating(text: str | None) -> Verdict | None:
    """Map a publisher's free-text rating ("Partly False", "फर्जी", "Missing context") to our verdict scale."""
    if not text:
        return None
    for pattern, verdict in _RATING_PATTERNS:
        if pattern.search(text):
            return verdict
    return None


_WORD = re.compile(r"[\wऀ-ॿ]+", re.UNICODE)
_STOP = {
    "the", "a", "an", "of", "in", "on", "to", "and", "or", "is", "are", "was", "were", "has", "have", "had", "that",
    "this", "for", "by", "with", "as", "at", "from", "it", "be", "been", "will", "said", "says", "than", "more",
    "के", "की", "का", "में", "है", "हैं", "और", "से", "को", "पर", "ने", "यह", "कि",
}


def keywords(text: str, limit: int = 12) -> list[str]:
    seen: list[str] = []
    for w in _WORD.findall(text.lower()):
        if len(w) > 2 and w not in _STOP and w not in seen:
            seen.append(w)
    return seen[:limit]


def token_overlap(a: str, b: str) -> float:
    ka, kb = set(keywords(a, 40)), set(keywords(b, 40))
    if not ka or not kb:
        return 0.0
    return len(ka & kb) / min(len(ka), len(kb))


def choose_route(claim_type: str, factcheck_hits: list[Evidence], *, strong_match: float = 0.6) -> Route:
    """Existing fact-check with a clear rating and a close text match → judge directly; else route by claim type."""
    for hit in factcheck_hits:
        if hit.rating and normalise_rating(hit.rating) and hit.relevance >= strong_match:
            return "judge"
    if claim_type == "statistic":
        return "stats"
    if claim_type == "legal":
        return "legal"
    return "corpus"


_LEGAL_REF = re.compile(
    r"\b(?:article|art\.?|अनुच्छेद)\s*(\d{1,3}[A-Z]?)\b|\b(?:section|sec\.?|धारा)\s*(\d{1,3}[A-Z]?(?:\(\d+\))?)",
    re.I,
)


def legal_refs(text: str) -> list[str]:
    """'Article 370', 'Section 153A', 'धारा 144' → ['Article 370', 'Section 153A', 'Section 144']."""
    out: list[str] = []
    for m in _LEGAL_REF.finditer(text):
        ref = f"Article {m.group(1).upper()}" if m.group(1) else f"Section {m.group(2).upper()}"
        if ref not in out:
            out.append(ref)
    return out


def apply_evidence_guard(
    verdict: Verdict, explanation: str, cited: list[int], confidence: float, n_evidence: int
) -> JudgeDecision:
    """A verdict must cite retrieved evidence. No valid citations → Unverifiable (never trust the model's memory)."""
    valid = sorted({c for c in cited if 1 <= c <= n_evidence})
    if verdict != "unverifiable" and not valid:
        return JudgeDecision(
            verdict="unverifiable",
            explanation="No retrieved evidence supports a verdict. " + explanation,
            evidence_positions=[],
            confidence=min(confidence, 0.3),
            guarded=True,
        )
    return JudgeDecision(verdict=verdict, explanation=explanation, evidence_positions=valid, confidence=confidence)


def rank_evidence(items: list[Evidence], limit: int = 8) -> list[Evidence]:
    """Fact-checks first (strongest signal), then by relevance; de-duplicate by URL/title."""
    order = {"factcheck": 0, "legal": 1, "stat": 1, "web": 2}
    seen: set[str] = set()
    out: list[Evidence] = []
    for e in sorted(items, key=lambda e: (order[e.kind], -e.relevance)):
        key = e.source_url or e.title
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out[:limit]
