from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class TaxonomyEntry:
    key: str
    label: str
    keywords: list[str]


@dataclass(frozen=True)
class ImageEvidence:
    sha256: str
    width: int
    height: int
    perceptual_hash: str


@dataclass(frozen=True)
class AnalysisInput:
    report_id: str
    description: str
    taxonomy: list[TaxonomyEntry]
    images: list[ImageEvidence]
    location_present: bool
    reporter_category: str | None


@dataclass
class AnalysisOutput:
    category: str
    confidence: float
    rationale: str
    uncertainty_flags: list[str]
    plate_candidates: list[dict[str, Any]]
    evidence_quality: dict[str, Any]
    extra: dict[str, Any] = field(default_factory=dict)


class AIProvider(Protocol):
    """Server-side AI adapter. Outputs are advisory suggestions for human review only."""

    provider_name: str
    model_name: str
    model_version: str
    prompt_version: str
    taxonomy_version: str

    async def analyze(self, payload: AnalysisInput) -> AnalysisOutput: ...
