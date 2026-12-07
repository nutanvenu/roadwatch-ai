import hashlib
import hmac
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from .. import storage
from ..ai.service import analyze_report
from ..audit import AuditActor, record
from ..config import get_settings
from ..db import get_session, get_sessionmaker
from ..defaults import EMERGENCY_NOTICE
from ..deps import client_key, public_tenant, request_id
from ..errors import ApiError, not_found
from ..evidence import process_upload
from ..models import Category, EvidenceAsset, IdempotencyRecord, Report, ReporterContact, Tenant
from ..rate_limit import limiter
from ..security import (
    anonymised_client_key,
    decrypt_contact,
    encrypt_contact,
    new_public_reference,
    new_secret_token,
    token_digest,
)
from ..status import ReportStatus, public_status
from .schemas import Receipt, ReportCreate, ReportCreated

logger = logging.getLogger("roadwatch.public")
router = APIRouter(prefix="/api/v1/public", tags=["public"])

RECEIVED_MESSAGE = (
    "Your report was received. Receiving a report does not mean the issue has been verified "
    "or that any enforcement action will occur."
)


@router.get("/config")
async def public_config(tenant: Tenant = Depends(public_tenant)) -> dict[str, Any]:
    settings = get_settings()
    return {
        "tenant": {"slug": tenant.slug, "name": tenant.name},
        "demo_mode": settings.demo_mode,
        "privacy_notice": tenant.config_json.get("privacy_notice"),
        "privacy_notice_version": tenant.config_json.get("privacy_notice_version"),
        "emergency_notice": EMERGENCY_NOTICE,
        "anonymity_statement": "You can submit without providing your identity.",
        "max_evidence": settings.max_evidence_per_report,
        "max_upload_bytes": settings.max_upload_bytes,
        "accepted_types": ["image/jpeg", "image/png", "image/webp"],
        "map_tile_url": settings.map_tile_url,
        "map_attribution": settings.map_attribution,
        "timezone": tenant.timezone,
    }


@router.get("/categories")
async def public_categories(
    tenant: Tenant = Depends(public_tenant), session: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    categories = (
        await session.scalars(
            select(Category)
            .where(Category.tenant_id == tenant.id, Category.active)
            .order_by(Category.sort_order, Category.label)
        )
    ).all()
    return [
        {"key": c.key, "label": c.label, "examples": c.examples, "parent_key": None}
        for c in categories
    ]


def _verify(token: str | None, digest: str | None) -> bool:
    return bool(token and digest and hmac.compare_digest(token_digest(token), digest))


async def _report_by_reference(session: AsyncSession, tenant: Tenant, reference: str) -> Report:
    report = await session.scalar(
        select(Report).where(Report.tenant_id == tenant.id, Report.public_reference == reference)
    )
    if report is None:
        raise not_found("Report")
    return report


@router.post("/reports", status_code=status.HTTP_201_CREATED, response_model=ReportCreated)
async def create_report(
    payload: ReportCreate,
    request: Request,
    tenant: Tenant = Depends(public_tenant),
    session: AsyncSession = Depends(get_session),
    idempotency_key: str | None = Header(default=None, max_length=128),
) -> Any:
    settings = get_settings()
    limiter.check(
        f"report:{anonymised_client_key(client_key(request))}",
        settings.public_report_limit_per_hour,
        3600,
    )
    if payload.immediate_danger:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "EMERGENCY_CALL_911",
            EMERGENCY_NOTICE + " This report was not submitted and no dispatch was requested.",
        )
    expected_notice = tenant.config_json.get("privacy_notice_version")
    if not payload.acknowledged or payload.privacy_notice_version != expected_notice:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "NOTICE_NOT_ACKNOWLEDGED",
            "Please read and acknowledge the current privacy notice before submitting",
            [{"field": "acknowledged", "message": "Acknowledgement of the current notice needed"}],
        )

    request_hash = hashlib.sha256(
        json.dumps(payload.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()
    key_hash: str | None = None
    if idempotency_key:
        if len(idempotency_key) < 8:
            raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key is too short")
        key_hash = hashlib.sha256(idempotency_key.encode()).hexdigest()
        existing = await session.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.tenant_id == tenant.id,
                IdempotencyRecord.scope == "public_report",
                IdempotencyRecord.key_hash == key_hash,
                IdempotencyRecord.created_at >= datetime.now(UTC) - timedelta(hours=24),
            )
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "IDEMPOTENCY_KEY_REUSED",
                    "This Idempotency-Key was already used with a different request",
                )
            stored = json.loads(decrypt_contact(str(existing.response_json["enc"])))
            return JSONResponse(stored, status_code=existing.status_code)

    category_id: uuid.UUID | None = None
    if payload.category_key:
        category = await session.scalar(
            select(Category).where(
                Category.tenant_id == tenant.id,
                Category.key == payload.category_key,
                Category.active,
            )
        )
        if category is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "UNKNOWN_CATEGORY",
                "Choose one of the listed categories",
                [{"field": "category_key", "message": "Unknown category"}],
            )
        category_id = category.id

    loc = payload.location
    receipt_token, upload_token = new_secret_token(), new_secret_token()
    expires = datetime.now(UTC) + timedelta(minutes=settings.upload_token_minutes)
    report = Report(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        public_reference=new_public_reference(),
        receipt_token_hash=token_digest(receipt_token),
        upload_token_hash=token_digest(upload_token),
        upload_expires_at=expires,
        category_id=category_id,
        reporter_requested_classification=payload.help_me_classify or category_id is None,
        description=payload.description,
        incident_time=payload.incident_time,
        location=(
            WKTElement(f"POINT({loc.longitude} {loc.latitude})", srid=4326)
            if loc.latitude is not None and loc.longitude is not None
            else None
        ),
        latitude=loc.latitude,
        longitude=loc.longitude,
        location_method=loc.method,
        location_text=loc.address_text,
        location_accuracy_m=loc.accuracy_meters,
        status=ReportStatus.RECEIVED,
        reporter_mode=payload.reporter.mode,
        privacy_notice_version=payload.privacy_notice_version,
        is_demo=settings.demo_mode,
        source_channel="web",
    )
    session.add(report)
    await session.flush()
    if payload.reporter.mode == "contact" and payload.reporter.contact_value:
        session.add(
            ReporterContact(
                tenant_id=tenant.id,
                report_id=report.id,
                contact_type=payload.reporter.contact_type or "email",
                encrypted_contact=encrypt_contact(payload.reporter.contact_value),
                consent_purpose="Optional follow-up about this report's status or clarification",
                consent_at=datetime.now(UTC),
            )
        )
    await record(
        session,
        AuditActor(tenant_id=tenant.id, request_id=request_id(request)),
        "report.created",
        "report",
        report.id,
        {"reporter_mode": report.reporter_mode, "location_method": loc.method},
    )
    body = jsonable_encoder(
        ReportCreated(
            reference=report.public_reference,
            receipt_token=receipt_token,
            upload_token=upload_token,
            upload_expires_at=expires,
            status=public_status(report.status),
            max_evidence=settings.max_evidence_per_report,
            max_upload_bytes=settings.max_upload_bytes,
            message=RECEIVED_MESSAGE,
        )
    )
    if key_hash:
        session.add(
            IdempotencyRecord(
                tenant_id=tenant.id,
                scope="public_report",
                key_hash=key_hash,
                request_hash=request_hash,
                response_json={"enc": encrypt_contact(json.dumps(body))},
                status_code=status.HTTP_201_CREATED,
            )
        )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT, "IDEMPOTENCY_CONFLICT", "Duplicate submission in progress"
        ) from exc
    return JSONResponse(body, status_code=status.HTTP_201_CREATED)


@router.post("/reports/{reference}/evidence", status_code=status.HTTP_201_CREATED)
async def upload_evidence(
    reference: str,
    request: Request,
    file: UploadFile = File(...),
    x_upload_token: str | None = Header(default=None),
    tenant: Tenant = Depends(public_tenant),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    settings = get_settings()
    limiter.check(
        f"upload:{anonymised_client_key(client_key(request))}",
        settings.public_upload_limit_per_hour,
        3600,
    )
    report = await _report_by_reference(session, tenant, reference)
    if not _verify(x_upload_token, report.upload_token_hash) or (
        report.upload_expires_at is None or report.upload_expires_at <= datetime.now(UTC)
    ):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "UPLOAD_TOKEN_INVALID",
            "The upload link is invalid or expired",
        )
    if report.status != ReportStatus.RECEIVED:
        raise ApiError(
            status.HTTP_409_CONFLICT, "REPORT_SUBMITTED", "Evidence can no longer be added"
        )
    count = await session.scalar(
        select(func.count()).select_from(EvidenceAsset).where(EvidenceAsset.report_id == report.id)
    )
    if (count or 0) >= settings.max_evidence_per_report:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "EVIDENCE_LIMIT",
            f"A report can include up to {settings.max_evidence_per_report} photos",
        )
    data = await file.read(settings.max_upload_bytes + 1)
    processed = process_upload(data, file.content_type)
    asset_id = uuid.uuid4()
    base = f"{tenant.id}/{report.id}/{asset_id}"
    keys = {
        "original": f"restricted/original/{base}.{processed.extension}",
        "derivative": f"working/{base}.{processed.extension}",
        "preview": f"preview/{base}.jpg",
    }
    await storage.put_object(keys["original"], processed.original, processed.mime_type)
    await storage.put_object(keys["derivative"], processed.derivative, processed.mime_type)
    await storage.put_object(keys["preview"], processed.preview, "image/jpeg")
    session.add(
        EvidenceAsset(
            id=asset_id,
            tenant_id=tenant.id,
            report_id=report.id,
            original_key=keys["original"],
            derivative_key=keys["derivative"],
            preview_key=keys["preview"],
            original_sha256=processed.original_sha256,
            derivative_sha256=processed.derivative_sha256,
            perceptual_hash=processed.perceptual_hash,
            mime_type=processed.mime_type,
            size_bytes=len(processed.original),
            width=processed.width,
            height=processed.height,
            exif_stripped=True,
        )
    )
    await record(
        session,
        AuditActor(tenant_id=tenant.id, request_id=request_id(request)),
        "evidence.uploaded",
        "evidence",
        asset_id,
        {"report_id": str(report.id), "mime_type": processed.mime_type, "size": len(data)},
    )
    await session.commit()
    return {
        "id": str(asset_id),
        "mime_type": processed.mime_type,
        "size_bytes": len(processed.original),
        "width": processed.width,
        "height": processed.height,
        "metadata_removed_from_working_copy": True,
    }


async def run_screening(report_id: uuid.UUID, req_id: str | None) -> None:
    async with get_sessionmaker()() as session:
        report = await session.get(Report, report_id)
        if report is None:
            return
        try:
            await analyze_report(session, report, None, req_id)
            await session.commit()
        except Exception:
            logger.exception("ai_screening_failed", extra={"request_id": req_id})
            await session.rollback()
            report = await session.get(Report, report_id)
            if report is not None and report.status == ReportStatus.SCREENING:
                report.status = ReportStatus.AWAITING_REVIEW
                await session.commit()


@router.post("/reports/{reference}/submit", response_model=Receipt)
async def submit_report(
    reference: str,
    request: Request,
    background: BackgroundTasks,
    x_upload_token: str | None = Header(default=None),
    tenant: Tenant = Depends(public_tenant),
    session: AsyncSession = Depends(get_session),
) -> Receipt:
    report = await _report_by_reference(session, tenant, reference)
    if not _verify(x_upload_token, report.upload_token_hash):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "UPLOAD_TOKEN_INVALID",
            "The upload link is invalid or expired",
        )
    if report.status != ReportStatus.RECEIVED:
        raise ApiError(
            status.HTTP_409_CONFLICT, "REPORT_SUBMITTED", "This report was already submitted"
        )
    report.status = ReportStatus.SCREENING
    report.upload_token_hash = None
    report.upload_expires_at = None
    await record(
        session,
        AuditActor(tenant_id=tenant.id, request_id=request_id(request)),
        "report.submitted",
        "report",
        report.id,
    )
    await session.commit()
    background.add_task(run_screening, report.id, request_id(request))
    return await _receipt(session, report)


async def _receipt(session: AsyncSession, report: Report) -> Receipt:
    evidence_count = await session.scalar(
        select(func.count()).select_from(EvidenceAsset).where(EvidenceAsset.report_id == report.id)
    )
    return Receipt(
        reference=report.public_reference,
        status=public_status(report.status),
        received_at=report.received_at,
        evidence_count=evidence_count or 0,
        message=RECEIVED_MESSAGE,
        next_steps=[
            "Authorized municipal staff may review the report; AI tools only make suggestions.",
            "There is no guarantee of enforcement, a specific outcome or a response time.",
            "Keep your reference ID and receipt code to check this limited status later.",
            "If anyone is in immediate danger, call 911.",
        ],
    )


@router.get("/reports/{reference}/receipt", response_model=Receipt)
async def get_receipt(
    reference: str,
    request: Request,
    x_receipt_token: str | None = Header(default=None),
    tenant: Tenant = Depends(public_tenant),
    session: AsyncSession = Depends(get_session),
) -> Receipt:
    limiter.check(
        f"receipt:{anonymised_client_key(client_key(request))}",
        get_settings().public_receipt_limit_per_hour,
        3600,
    )
    report = await session.scalar(
        select(Report).where(Report.tenant_id == tenant.id, Report.public_reference == reference)
    )
    # Same response for unknown references and wrong tokens to avoid reference probing.
    if report is None or not _verify(x_receipt_token, report.receipt_token_hash):
        raise not_found("Report")
    return await _receipt(session, report)
