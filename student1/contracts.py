"""Guide-aligned public evidence and idea card records."""

from dataclasses import dataclass, field


@dataclass
class IdeaCard:
    id: str
    name: str
    source: str
    url: str
    published_at: str
    fetched_at: str
    text: str
    summary: str
    problem: str | None = None
    customer: str | None = None
    niche_tags: list[str] = field(default_factory=list)
    stage: str = "unknown"
    funding_usd: int | None = None


@dataclass
class EvidenceItem:
    evidence_id: str
    card_id: str
    quote: str
    source: str
    url: str
    retrieved_at: str
