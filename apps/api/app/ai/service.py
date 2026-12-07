import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from geoalchemy2.functions import ST_DWithin
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import AuditActor, record
from ..config import get_settings
from ..evidence import hamming
from ..models import AIAnalysis, Category, EvidenceAsset, Report, Tenant
from ..status import ReportStatus, can_transition
from .base import AIProvider, AnalysisInput, ImageEvidence, TaxonomyEntry
from .mock import MockProvider

ELEVATED_CATEGORIES = frozenset({"emergency_access", "school_zone_safety"})
DUPLICATE_RADIUS_M = 150
DUPLICATE_WINDOW = timedelta(hours=72)


def get_provider() -> AIProvider:
    settings = get_settings()
    if settings.ai_provider == "mock":
        return MockProvider(settings.model_name)
    raise RuntimeError(f"Unsupported AI provider: {settings.ai_provider}")


async def _duplicate_candidates(
    session: AsyncSession, report: Report, assets: list[EvidenceAsset]
) -> list[dict[str, Any]]:
    candidates: dict[uuid.UUID, dict[str, Any]] = {}
    window_start = report.received_at - DUPLICATE_WINDOW
    if report.location is not None:
        nearby = (
            await session.scalars(
                select(Report).where(
                    Report.tenant_id == report.tenant_id,
                    Report.id != report.id,
                    Report.received_at >= window_start,
                    Report.received_at <= report.received_at + DUPLICATE_WINDOW,
                    Report.location.is_not(None),
                    ST_DWithin(Report.location, report.location, DUPLICATE_RADIUS_M),
                )
            )
        ).all()
        for other in nearby:
            same_category = (
                other.category_id is not None and other.category_id == report.category_id
            )
            candidates[other.id] = {
                "report_id": str(other.id),
                "public_reference": other.public_reference,
                "similarity": 0.7 if same_category else 0.5,
                "signals": ["within_150m", "within_72h"]
                + (["same_category"] if same_category else []),
            }
    hashes = [asset.perceptual_hash for asset in assets]
    if hashes:
        others = (
            await session.execute(
                select(EvidenceAsset.perceptual_hash, Report)
                .join(Report, Report.id == EvidenceAsset.report_id)
                .where(
                    Report.tenant_id == report.tenant_id,
                    Report.id != report.id,
                    Report.received_at >= window_start,
                    Report.received_at <= report.received_at + DUPLICATE_WINDOW,
                )
            )
        ).all()
        for other_hash, other in others:
            if min(hamming(other_hash, own) for own in hashes) <= 6:
                entry = candidates.setdefault(
                    other.id,
                    {
                        "report_id": str(other.id),
                        "public_reference": other.public_reference,
                        "similarity": 0.6,
                        "signals": [],
                    },
                )
                entry["similarity"] = max(entry["similarity"], 0.9)
                if "similar_image" not in entry["signals"]:
                    entry["signals"].append("similar_image")
    return sorted(candidates.values(), key=lambda item: -float(item["similarity"]))[:5]


async def analyze_report(
    session: AsyncSession, report: Report, requested_by: uuid.UUID | None, request_id: str | None
) -> AIAnalysis:
    provider = get_provider()
    tenant = await session.get(Tenant, report.tenant_id)
    assert tenant is not None
    categories = (
        await session.scalars(
            select(Category).where(Category.tenant_id == report.tenant_id, Category.active)
        )
    ).all()
    assets = list(
        (
            await session.scalars(select(EvidenceAsset).where(EvidenceAsset.report_id == report.id))
        ).all()
    )
    reporter_category = next((c.key for c in categories if c.id == report.category_id), None)
    output = await provider.analyze(
        AnalysisInput(
            report_id=str(report.id),
            description=report.description,
            taxonomy=[
                TaxonomyEntry(c.key, c.label, [str(k).lower() for k in c.keywords])
                for c in categories
            ],
            images=[
                ImageEvidence(a.derivative_sha256, a.width, a.height, a.perceptual_hash)
                for a in assets
            ],
            location_present=report.location is not None,
            reporter_category=reporter_category,
        )
    )
    duplicates = await _duplicate_candidates(session, report, assets)
    now = datetime.now(UTC)
    analysis_id = uuid.uuid4()
    document: dict[str, Any] = {
        "analysis_id": str(analysis_id),
        "report_id": report.public_reference,
        "model_provider": provider.provider_name,
        "model_name": provider.model_name,
        "model_version": provider.model_version,
        "prompt_version": provider.prompt_version,
        "taxonomy_version": provider.taxonomy_version,
        "created_at": now.isoformat(),
        "classification": {
            "category": output.category,
            "confidence": output.confidence,
            "rationale": output.rationale,
            "uncertainty_flags": output.uncertainty_flags,
        },
        "plate_candidates": output.plate_candidates,
        "evidence_quality": output.evidence_quality,
        "duplicate_candidates": duplicates,
        "human_review_required": True,
        "advisory_only": True,
    }
    analysis = AIAnalysis(
        id=analysis_id,
        tenant_id=report.tenant_id,
        report_id=report.id,
        provider=provider.provider_name,
        model_name=provider.model_name,
        model_version=provider.model_version,
        prompt_version=provider.prompt_version,
        taxonomy_version=provider.taxonomy_version,
        output_json=document,
        confidence=output.confidence,
        requested_by=requested_by,
        created_at=now,
    )
    session.add(analysis)
    threshold = float(tenant.config_json.get("ai_priority_threshold", 0.7))
    # Confidence only affects queue ordering; AI never changes a disposition.
    report.ai_confidence = output.confidence
    report.priority = (
        "elevated"
        if output.category in ELEVATED_CATEGORIES and output.confidence >= threshold
        else "normal"
    )
    report.duplicate_flag = bool(duplicates)
    if report.status == ReportStatus.SCREENING and can_transition(
        report.status, ReportStatus.AWAITING_REVIEW
    ):
        report.status = ReportStatus.AWAITING_REVIEW
    await record(
        session,
        AuditActor(tenant_id=report.tenant_id, user_id=requested_by, request_id=request_id),
        "ai.analysis_completed",
        "report",
        report.id,
        {
            "analysis_id": str(analysis_id),
            "provider": provider.provider_name,
            "model_version": provider.model_version,
            "confidence": output.confidence,
            "duplicate_candidates": len(duplicates),
        },
    )
    return analysis
