"""Structured outputs every model must return. Validated with Pydantic before anything is saved."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# SemEval-2020 Task 11 propaganda techniques (snake_case).
PropagandaTechnique = Literal[
    "loaded_language",
    "name_calling",
    "repetition",
    "exaggeration_minimisation",
    "doubt",
    "appeal_to_fear",
    "flag_waving",
    "causal_oversimplification",
    "slogans",
    "appeal_to_authority",
    "black_and_white_fallacy",
    "thought_terminating_cliche",
    "whataboutism",
    "straw_man",
    "red_herring",
    "bandwagon",
    "reductio_ad_hitlerum",
    "obfuscation",
]

ClaimType = Literal["statistic", "legal", "event", "quote", "other"]
EntityKind = Literal["person", "party", "organisation", "place", "government_body"]


class TriageResult(BaseModel):
    is_civic: bool = Field(description="True for politics, governance, policy, crime, economy, infrastructure, public services")
    topic: str = Field(max_length=60)
    districts: list[str] = Field(default_factory=list, description="UP districts/cities mentioned, as written")
    parties_mentioned: list[str] = Field(default_factory=list)
    contentious: bool = Field(description="Politically contested or emotionally charged framing")
    confidence: float = Field(ge=0, le=1)


class Entity(BaseModel):
    name: str
    kind: EntityKind


class StanceOut(BaseModel):
    party: str = Field(description="Party name or abbreviation as it appears (e.g. BJP, SP, Congress)")
    score: int = Field(ge=-2, le=2, description="-2 very negative … 0 neutral … +2 very positive toward the party")
    reasoning: str = Field(max_length=600)
    evidence_quotes: list[str] = Field(default_factory=list, max_length=4, description="Exact quotes from the article")


class PropagandaOut(BaseModel):
    technique: PropagandaTechnique
    quote: str = Field(description="Exact span copied from the article text")
    explanation: str = Field(max_length=400)


class ClaimOut(BaseModel):
    text: str = Field(max_length=500, description="A single checkable factual claim, self-contained")
    type: ClaimType
    checkworthiness: float = Field(ge=0, le=1)


class ArticleAnalysis(BaseModel):
    entities: list[Entity] = Field(default_factory=list)
    stances: list[StanceOut] = Field(default_factory=list)
    propaganda: list[PropagandaOut] = Field(default_factory=list)
    claims: list[ClaimOut] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)


class SummaryOut(BaseModel):
    summary: str = Field(max_length=600, description="Neutral, max 3 sentences, no adjectives of judgement")
    neutral_headline: str = Field(max_length=140)


class CleanupOut(BaseModel):
    cleaned_text: str
    removed_boilerplate: bool


class StatPlan(BaseModel):
    """What to look up for a statistical claim."""

    metric_terms: list[str] = Field(description="Words describing the statistic, e.g. ['unemployment', 'rate']")
    places: list[str] = Field(default_factory=list, description="States/districts/cities named, as written")
    period: str | None = Field(default=None, description="Year or period claimed, e.g. '2023' or '2023-24'")
    claimed_value: float | None = None
    unit: str | None = None


class JudgeOut(BaseModel):
    verdict: Literal["true", "mostly_true", "misleading", "false", "unverifiable"]
    explanation: str = Field(max_length=900, description="2-4 neutral sentences citing evidence as [n]")
    evidence_ids: list[int] = Field(default_factory=list, description="Numbers of the evidence items relied on")
    confidence: float = Field(ge=0, le=1)


def locate_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Find a model-provided quote in the source. Quotes we can't find are dropped (anti-hallucination)."""
    q = quote.strip().strip('"“”')
    if len(q) < 3:
        return None
    idx = text.find(q)
    if idx == -1:
        lowered = text.lower()
        idx = lowered.find(q.lower())
    return (idx, idx + len(q)) if idx != -1 else None
