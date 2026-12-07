import base64
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from geoalchemy2.elements import WKTElement
from sqlalchemy import Select, and_, case, func, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from .. import storage
from ..ai.service import analyze_report
from ..analytics import count_map
from ..audit import record, serialize
from ..db import get_session
from ..deps import Principal, current_principal, require
from ..errors import ApiError, forbidden, not_found
from ..models import (
    AIAnalysis,
    Assignment,
    AuditEvent,
    Category,
    EvidenceAsset,
    Notification,
    Report,
    ReporterContact,
    ReviewAction,
    Team,
)
from ..rbac import Perm
from ..security import decrypt_contact
from ..status import ACTIONS, QUEUE_STATUSES, ReportStatus, ensure_transition
from .schemas import ActionIn, AssignIn, CorrectionIn

router = APIRouter(prefix="/api/v1/staff", tags=["staff"])
RESTRICTED = "[restricted – requires sensitive evidence scope]"


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise not_found("Report") from exc


async def load_report(
    session: AsyncSession, principal: Principal, report_id: str, *, for_update: bool = False
) -> Report:
    query = select(Report).where(
        Report.id == _uuid(report_id), Report.tenant_id == principal.tenant_id
    )
    report = await session.scalar(query.with_for_update(key_share=True) if for_update else query)
    if report is None:
        raise not_found("Report")
    return report


async def _categories(session: AsyncSession, tenant_id: uuid.UUID) -> dict[uuid.UUID, Category]:
    rows = (await session.scalars(select(Category).where(Category.tenant_id == tenant_id))).all()
    return {row.id: row for row in rows}


def _cursor_encode(values: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values, default=str).encode()).decode()


def _cursor_decode(cursor: str) -> list[Any]:
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(decoded, list) or len(decoded) != 3:
            raise ValueError
        return decoded
    except (ValueError, json.JSONDecodeError) as exc:
        raise ApiError(400, "INVALID_CURSOR", "The pagination cursor is invalid") from exc


def _generalized(value: float | None) -> float | None:
    return round(value, 3) if value is not None else None


@router.get("/dashboard")
async def dashboard(
    principal: Principal = Depends(require(Perm.REPORTS_READ)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(Report.status, func.count())
            .where(
                Report.tenant_id == principal.tenant_id,
                Report.status != ReportStatus.RECEIVED,
            )
            .group_by(Report.status)
        )
    ).all()
    by_status = {row[0]: int(row[1]) for row in rows}
    duplicate_flagged = await session.scalar(
        select(func.count())
        .select_from(Report)
        .where(Report.tenant_id == principal.tenant_id, Report.duplicate_flag)
    )
    elevated = await session.scalar(
        select(func.count())
        .select_from(Report)
        .where(
            Report.tenant_id == principal.tenant_id,
            Report.priority == "elevated",
            Report.status.in_(list(QUEUE_STATUSES)),
        )
    )
    oldest = await session.scalar(
        select(func.min(Report.received_at)).where(
            Report.tenant_id == principal.tenant_id, Report.status == ReportStatus.AWAITING_REVIEW
        )
    )
    return {
        "total": sum(by_status.values()),
        "by_status": by_status,
        "unreviewed": sum(
            by_status.get(s, 0) for s in ("received", "screening", "awaiting_review")
        ),
        "accepted": sum(by_status.get(s, 0) for s in ("accepted_for_routing", "assigned")),
        "closed": sum(
            by_status.get(s, 0)
            for s in ("closed", "resolved", "duplicate", "insufficient_evidence", "out_of_scope")
        ),
        "duplicate_flagged": duplicate_flagged or 0,
        "out_of_scope": by_status.get("out_of_scope", 0),
        "elevated_priority_in_queue": elevated or 0,
        "oldest_awaiting_review": oldest,
        "caveat": "Counts are citizen-submitted reports, not verified incidents.",
    }


@router.get("/reports")
async def list_reports(
    principal: Principal = Depends(require(Perm.REPORTS_READ)),
    session: AsyncSession = Depends(get_session),
    status_filter: str | None = Query(default=None, alias="status", max_length=400),
    category: str | None = Query(default=None, max_length=64),
    priority: str | None = Query(default=None, pattern="^(normal|elevated)$"),
    duplicate: bool | None = None,
    team_id: str | None = None,
    q: str | None = Query(default=None, max_length=100),
    sort: str = Query(default="priority", pattern="^(priority|newest|oldest)$"),
    cursor: str | None = None,
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    categories = await _categories(session, principal.tenant_id)
    query: Select[tuple[Report]] = select(Report).where(
        Report.tenant_id == principal.tenant_id, Report.status != ReportStatus.RECEIVED
    )
    if status_filter:
        statuses = [s.strip() for s in status_filter.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in ReportStatus.__members__.values()]
        if invalid:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Unknown status filter",
                [{"field": "status", "message": f"Unknown: {', '.join(invalid)}"}],
            )
        query = query.where(Report.status.in_(statuses))
    if category:
        cat_ids = [c.id for c in categories.values() if c.key == category]
        query = query.where(Report.category_id.in_(cat_ids))
    if priority:
        query = query.where(Report.priority == priority)
    if duplicate is not None:
        query = query.where(Report.duplicate_flag.is_(duplicate))
    if team_id:
        query = query.where(
            Report.id.in_(
                select(Assignment.report_id).where(
                    Assignment.team_id == _uuid(team_id), Assignment.active
                )
            )
        )
    if q:
        pattern = f"%{q.replace('%', r'\%').replace('_', r'\_')}%"
        query = query.where(
            or_(Report.public_reference.ilike(pattern), Report.description.ilike(pattern))
        )
    rank = case((Report.priority == "elevated", 0), else_=1)
    if sort == "priority":
        order: tuple[Any, ...] = (rank.asc(), Report.received_at.asc(), Report.id.asc())
        key: Any = tuple_(rank, Report.received_at, Report.id)
    elif sort == "oldest":
        order = (Report.received_at.asc(), Report.id.asc())
        key = tuple_(Report.received_at, Report.id)
    else:
        order = (Report.received_at.desc(), Report.id.desc())
        key = tuple_(Report.received_at, Report.id)
    if cursor:
        first, at, last = _cursor_decode(cursor)
        try:
            at_value, id_value = datetime.fromisoformat(str(at)), uuid.UUID(str(last))
        except ValueError as exc:
            raise ApiError(400, "INVALID_CURSOR", "The pagination cursor is invalid") from exc
        if sort == "priority":
            query = query.where(
                key > tuple_(literal(int(first)), literal(at_value), literal(id_value))
            )
        elif sort == "oldest":
            query = query.where(key > tuple_(literal(at_value), literal(id_value)))
        else:
            query = query.where(key < tuple_(literal(at_value), literal(id_value)))
    rows = list((await session.scalars(query.order_by(*order).limit(limit + 1))).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    ids = [r.id for r in rows]
    counts = (
        count_map(
            (
                await session.execute(
                    select(EvidenceAsset.report_id, func.count())
                    .where(EvidenceAsset.report_id.in_(ids))
                    .group_by(EvidenceAsset.report_id)
                )
            ).all()
        )
        if ids
        else {}
    )
    latest: dict[uuid.UUID, AIAnalysis] = {}
    if ids:
        for analysis in (
            await session.scalars(
                select(AIAnalysis)
                .where(AIAnalysis.report_id.in_(ids))
                .order_by(AIAnalysis.created_at.asc())
            )
        ).all():
            latest[analysis.report_id] = analysis
    teams = await _active_team_names(session, ids)
    items = []
    for report in rows:
        cat = categories.get(report.category_id) if report.category_id else None
        suggestion = latest.get(report.id)
        items.append(
            {
                "id": str(report.id),
                "reference": report.public_reference,
                "received_at": report.received_at,
                "status": report.status,
                "category": {"key": cat.key, "label": cat.label} if cat else None,
                "ai_suggestion": (
                    {
                        "category": suggestion.output_json["classification"]["category"],
                        "confidence": suggestion.confidence,
                    }
                    if suggestion
                    else None
                ),
                "evidence_count": int(counts.get(report.id, 0)),
                "has_location": report.location is not None,
                "duplicate_flag": report.duplicate_flag,
                "priority": report.priority,
                "assigned_team": teams.get(report.id),
                "is_demo": report.is_demo,
            }
        )
    next_cursor = None
    if has_more and rows:
        last_row = rows[-1]
        next_cursor = _cursor_encode(
            [
                0 if last_row.priority == "elevated" else 1,
                last_row.received_at.isoformat(),
                str(last_row.id),
            ]
        )
    return {"items": items, "next_cursor": next_cursor, "limit": limit}


async def _active_team_names(
    session: AsyncSession, report_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, str]]:
    if not report_ids:
        return {}
    rows = (
        await session.execute(
            select(Assignment.report_id, Team.id, Team.name)
            .join(Team, Team.id == Assignment.team_id)
            .where(Assignment.report_id.in_(report_ids), Assignment.active)
        )
    ).all()
    return {row[0]: {"id": str(row[1]), "name": row[2]} for row in rows}


def _mask_analysis(document: dict[str, Any], sensitive: bool) -> dict[str, Any]:
    if sensitive:
        return document
    masked = dict(document)
    masked["plate_candidates"] = [
        {"text": RESTRICTED, "confidence": p.get("confidence"), "bbox": p.get("bbox")}
        for p in document.get("plate_candidates", [])
    ]
    return masked


async def report_detail(
    session: AsyncSession, principal: Principal, report: Report, sensitive: bool
) -> dict[str, Any]:
    categories = await _categories(session, principal.tenant_id)
    cat = categories.get(report.category_id) if report.category_id else None
    assets = (
        await session.scalars(
            select(EvidenceAsset)
            .where(EvidenceAsset.report_id == report.id)
            .order_by(EvidenceAsset.created_at)
        )
    ).all()
    analyses = (
        await session.scalars(
            select(AIAnalysis)
            .where(AIAnalysis.report_id == report.id)
            .order_by(AIAnalysis.created_at.desc())
        )
    ).all()
    actions = (
        await session.scalars(
            select(ReviewAction)
            .where(ReviewAction.report_id == report.id)
            .order_by(ReviewAction.created_at)
        )
    ).all()
    audit = (
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.tenant_id == principal.tenant_id,
                or_(
                    AuditEvent.resource_id == str(report.id),
                    AuditEvent.metadata_json["report_id"].astext == str(report.id),
                ),
            )
            .order_by(AuditEvent.seq)
        )
    ).all()
    notifications = (
        await session.scalars(
            select(Notification)
            .where(Notification.report_id == report.id)
            .order_by(Notification.created_at)
        )
    ).all()
    contact_available = (
        await session.scalar(
            select(func.count())
            .select_from(ReporterContact)
            .where(ReporterContact.report_id == report.id)
        )
    ) or 0
    duplicate_of = (
        await session.get(Report, report.duplicate_of_id) if report.duplicate_of_id else None
    )
    teams = await _active_team_names(session, [report.id])
    evidence = []
    for asset in assets:
        item: dict[str, Any] = {
            "id": str(asset.id),
            "mime_type": asset.mime_type,
            "size_bytes": asset.size_bytes,
            "width": asset.width,
            "height": asset.height,
            "metadata_removed": asset.exif_stripped,
            "original_sha256": asset.original_sha256,
            "preview_url": storage.signed_url(asset.preview_key),
            "preview_kind": "blurred",
        }
        if sensitive:
            item["derivative_url"] = storage.signed_url(asset.derivative_key)
            item["original_url"] = storage.signed_url(asset.original_key)
        evidence.append(item)
    return {
        "id": str(report.id),
        "reference": report.public_reference,
        "status": report.status,
        "priority": report.priority,
        "received_at": report.received_at,
        "updated_at": report.updated_at,
        "first_reviewed_at": report.first_reviewed_at,
        "incident_time": report.incident_time,
        "category": {"key": cat.key, "label": cat.label} if cat else None,
        "reporter_requested_classification": report.reporter_requested_classification,
        "description": report.description,
        "location": {
            "method": report.location_method,
            "text": (
                report.location_text
                if sensitive or not report.location_text
                else "Address provided (restricted – requires sensitive evidence scope)"
            ),
            "latitude": report.latitude if sensitive else _generalized(report.latitude),
            "longitude": report.longitude if sensitive else _generalized(report.longitude),
            "precision": "exact" if sensitive else "generalized_~100m",
            "accuracy_meters": report.location_accuracy_m,
        },
        "reporter_mode": report.reporter_mode,
        "contact_available": bool(contact_available),
        "duplicate_flag": report.duplicate_flag,
        "duplicate_of": (
            {"id": str(duplicate_of.id), "reference": duplicate_of.public_reference}
            if duplicate_of
            else None
        ),
        "reviewed_plate_text": (
            report.reviewed_plate_text
            if sensitive
            else (RESTRICTED if report.reviewed_plate_text else None)
        ),
        "closed_reason": report.closed_reason,
        "assigned_team": teams.get(report.id),
        "is_demo": report.is_demo,
        "sensitive_view": sensitive,
        "evidence": evidence,
        "ai_analyses": [
            {
                "id": str(a.id),
                "created_at": a.created_at,
                "provider": a.provider,
                "model_name": a.model_name,
                "model_version": a.model_version,
                "prompt_version": a.prompt_version,
                "confidence": a.confidence,
                "output": _mask_analysis(a.output_json, sensitive),
                "label": "AI suggestion",
            }
            for a in analyses
        ],
        "review_actions": [
            {
                "id": str(a.id),
                "action": a.action,
                "field": a.field,
                "old_value": a.old_value
                if (sensitive or not a.sensitive)
                else {"value": RESTRICTED},
                "new_value": a.new_value
                if (sensitive or not a.sensitive)
                else {"value": RESTRICTED},
                "from_status": a.from_status,
                "to_status": a.to_status,
                "reason": a.reason,
                "actor_id": str(a.actor_id),
                "created_at": a.created_at,
            }
            for a in actions
        ],
        "notifications": [
            {"id": str(n.id), "status": n.status, "created_at": n.created_at} for n in notifications
        ],
        "audit_timeline": [serialize(event) for event in audit],
    }


@router.get("/reports/{report_id}")
async def get_report(
    report_id: str,
    include_sensitive: bool = False,
    principal: Principal = Depends(require(Perm.REPORTS_READ)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    report = await load_report(session, principal, report_id)
    if include_sensitive:
        if not principal.has(Perm.SENSITIVE_EVIDENCE):
            await record(
                session, principal.actor, "report.sensitive_view_denied", "report", report.id
            )
            await session.commit()
            raise forbidden("Viewing sensitive evidence requires a separate permission scope")
        await record(
            session,
            principal.actor,
            "report.sensitive_viewed",
            "report",
            report.id,
            {"fields": ["original_images", "plate_candidates", "exact_coordinates"]},
        )
    detail = await report_detail(session, principal, report, include_sensitive)
    await session.commit()
    return detail


@router.get("/reports/{report_id}/contact")
async def get_contact(
    report_id: str,
    principal: Principal = Depends(require(Perm.REPORTS_READ, Perm.SENSITIVE_CONTACT)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    report = await load_report(session, principal, report_id)
    contact = await session.scalar(
        select(ReporterContact).where(
            ReporterContact.report_id == report.id, ReporterContact.tenant_id == principal.tenant_id
        )
    )
    if contact is None:
        raise not_found("Contact")
    await record(session, principal.actor, "contact.viewed", "report", report.id)
    await session.commit()
    return {
        "contact_type": contact.contact_type,
        "contact_value": decrypt_contact(contact.encrypted_contact),
        "consent_purpose": contact.consent_purpose,
        "consent_at": contact.consent_at,
    }


def _action(principal: Principal, report: Report, action: str, **fields: Any) -> ReviewAction:
    return ReviewAction(
        tenant_id=principal.tenant_id,
        report_id=report.id,
        actor_id=principal.user.id,
        action=action,
        **fields,
    )


@router.patch("/reports/{report_id}")
async def correct_report(
    report_id: str,
    payload: CorrectionIn,
    principal: Principal = Depends(require(Perm.REPORTS_CORRECT)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    report = await load_report(session, principal, report_id, for_update=True)
    if report.status == ReportStatus.CLOSED:
        raise ApiError(status.HTTP_409_CONFLICT, "REPORT_CLOSED", "Closed reports cannot be edited")
    changed: list[str] = []
    if payload.category_key is not None:
        category = await session.scalar(
            select(Category).where(
                Category.tenant_id == principal.tenant_id, Category.key == payload.category_key
            )
        )
        if category is None:
            raise ApiError(
                422,
                "UNKNOWN_CATEGORY",
                "Unknown category",
                [{"field": "category_key", "message": "Unknown category"}],
            )
        categories = await _categories(session, principal.tenant_id)
        old = categories.get(report.category_id) if report.category_id else None
        if report.category_id != category.id:
            session.add(
                _action(
                    principal,
                    report,
                    "correction",
                    field="category",
                    old_value={"value": old.key if old else None},
                    new_value={"value": category.key},
                    reason=payload.reason,
                )
            )
            report.category_id = category.id
            changed.append("category")
    if payload.description is not None and payload.description != report.description:
        session.add(
            _action(
                principal,
                report,
                "correction",
                field="description",
                old_value={"value": report.description},
                new_value={"value": payload.description},
                reason=payload.reason,
            )
        )
        report.description = payload.description
        changed.append("description")
    if payload.plate_text is not None:
        if not principal.has(Perm.SENSITIVE_EVIDENCE):
            raise forbidden("Correcting plate text requires the sensitive evidence scope")
        if payload.plate_text != report.reviewed_plate_text:
            session.add(
                _action(
                    principal,
                    report,
                    "correction",
                    field="plate_text",
                    old_value={"value": report.reviewed_plate_text},
                    new_value={"value": payload.plate_text},
                    reason=payload.reason,
                    sensitive=True,
                )
            )
            report.reviewed_plate_text = payload.plate_text
            changed.append("plate_text")
    if payload.latitude is not None and payload.longitude is not None:
        session.add(
            _action(
                principal,
                report,
                "correction",
                field="location",
                old_value={"latitude": report.latitude, "longitude": report.longitude},
                new_value={"latitude": payload.latitude, "longitude": payload.longitude},
                reason=payload.reason,
                sensitive=True,
            )
        )
        report.latitude, report.longitude = payload.latitude, payload.longitude
        report.location = WKTElement(f"POINT({payload.longitude} {payload.latitude})", srid=4326)
        report.location_method = (
            "map_pin" if report.location_method == "unknown" else report.location_method
        )
        changed.append("location")
    if payload.location_text is not None and payload.location_text != report.location_text:
        session.add(
            _action(
                principal,
                report,
                "correction",
                field="location_text",
                old_value={"value": report.location_text},
                new_value={"value": payload.location_text},
                reason=payload.reason,
                sensitive=True,
            )
        )
        report.location_text = payload.location_text
        changed.append("location_text")
    if changed:
        report.updated_at = datetime.now(UTC)
        report.first_reviewed_at = report.first_reviewed_at or datetime.now(UTC)
        await record(
            session, principal.actor, "report.corrected", "report", report.id, {"fields": changed}
        )
    detail = await report_detail(session, principal, report, False)
    await session.commit()
    return detail


@router.post("/reports/{report_id}/actions")
async def report_action(
    report_id: str,
    payload: ActionIn,
    principal: Principal = Depends(require(Perm.REPORTS_ACT)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    report = await load_report(session, principal, report_id, for_update=True)
    target, reason_required = ACTIONS[payload.action]
    reason = (payload.reason or "").strip() or None
    if payload.action == "accept_for_routing" and principal.tenant.config_json.get(
        "require_accept_reason"
    ):
        reason_required = True
    if reason_required and not reason:
        raise ApiError(
            422,
            "REASON_REQUIRED",
            "A reason or comment is required for this action",
            [{"field": "reason", "message": "Required"}],
        )
    ensure_transition(report.status, target)
    if payload.action == "request_information":
        has_contact = await session.scalar(
            select(func.count())
            .select_from(ReporterContact)
            .where(ReporterContact.report_id == report.id)
        )
        if not has_contact:
            raise ApiError(
                409,
                "NO_CONTACT_CHANNEL",
                "This report has no optional contact, so clarification cannot be requested",
            )
    duplicate_of: Report | None = None
    if payload.action == "mark_duplicate":
        if not payload.duplicate_of_reference:
            raise ApiError(
                422,
                "DUPLICATE_REFERENCE_REQUIRED",
                "Link the existing report reference",
                [{"field": "duplicate_of_reference", "message": "Required"}],
            )
        duplicate_of = await session.scalar(
            select(Report).where(
                Report.tenant_id == principal.tenant_id,
                Report.public_reference == payload.duplicate_of_reference.strip().upper(),
            )
        )
        if duplicate_of is None or duplicate_of.id == report.id:
            raise ApiError(
                422,
                "DUPLICATE_REFERENCE_INVALID",
                "Linked report was not found",
                [{"field": "duplicate_of_reference", "message": "Not found"}],
            )
        report.duplicate_of_id = duplicate_of.id
    previous = report.status
    report.status = target
    now = datetime.now(UTC)
    if payload.action == "claim":
        report.claimed_by = principal.user.id
    if payload.action == "release":
        report.claimed_by = None
    if payload.action == "close":
        report.closed_reason = reason
    report.first_reviewed_at = report.first_reviewed_at or now
    report.updated_at = now
    session.add(
        _action(
            principal,
            report,
            payload.action,
            from_status=previous,
            to_status=target,
            reason=reason,
            new_value={"duplicate_of": str(duplicate_of.id)} if duplicate_of else None,
        )
    )
    await record(
        session,
        principal.actor,
        f"report.action.{payload.action}",
        "report",
        report.id,
        {"from": previous, "to": target, "reason_provided": bool(reason)},
    )
    detail = await report_detail(session, principal, report, False)
    await session.commit()
    return detail


async def _assign(
    report_id: str, payload: AssignIn, principal: Principal, session: AsyncSession
) -> dict[str, Any]:
    report = await load_report(session, principal, report_id, for_update=True)
    try:
        team_uuid = uuid.UUID(payload.team_id)
    except ValueError as exc:
        raise not_found("Team") from exc
    team = await session.scalar(
        select(Team).where(Team.id == team_uuid, Team.tenant_id == principal.tenant_id, Team.active)
    )
    if team is None:
        raise not_found("Team")
    ensure_transition(report.status, ReportStatus.ASSIGNED)
    for existing in (
        await session.scalars(
            select(Assignment).where(and_(Assignment.report_id == report.id, Assignment.active))
        )
    ).all():
        existing.active = False
    session.add(
        Assignment(
            tenant_id=principal.tenant_id,
            report_id=report.id,
            team_id=team.id,
            assigned_by=principal.user.id,
            note=payload.note,
        )
    )
    previous = report.status
    report.status = ReportStatus.ASSIGNED
    session.add(
        _action(
            principal,
            report,
            "assign",
            from_status=previous,
            to_status=ReportStatus.ASSIGNED,
            reason=payload.note,
            new_value={"team": team.name},
        )
    )
    await record(
        session,
        principal.actor,
        "report.assigned",
        "report",
        report.id,
        {"team_id": str(team.id), "from": previous},
    )
    detail = await report_detail(session, principal, report, False)
    await session.commit()
    return detail


@router.post("/reports/{report_id}/assign")
async def assign_report(
    report_id: str,
    payload: AssignIn,
    principal: Principal = Depends(require(Perm.REPORTS_ASSIGN)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _assign(report_id, payload, principal, session)


@router.post("/reports/{report_id}/assignments", include_in_schema=False)
async def assign_report_alias(
    report_id: str,
    payload: AssignIn,
    principal: Principal = Depends(require(Perm.REPORTS_ASSIGN)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _assign(report_id, payload, principal, session)


@router.post("/reports/{report_id}/analysis")
async def rerun_analysis(
    report_id: str,
    principal: Principal = Depends(require(Perm.AI_RUN)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    report = await load_report(session, principal, report_id)
    if report.status == ReportStatus.CLOSED:
        raise ApiError(409, "REPORT_CLOSED", "Closed reports cannot be re-analyzed")
    await analyze_report(session, report, principal.user.id, principal.request_id)
    detail = await report_detail(session, principal, report, False)
    await session.commit()
    return detail


@router.get("/categories")
async def staff_categories(
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    if not (
        principal.has(Perm.REPORTS_READ)
        or principal.has(Perm.ANALYTICS_READ)
        or principal.has(Perm.ADMIN_MANAGE)
    ):
        raise forbidden()
    rows = (
        await session.scalars(
            select(Category)
            .where(Category.tenant_id == principal.tenant_id)
            .order_by(Category.sort_order, Category.label)
        )
    ).all()
    return [
        {
            "id": str(c.id),
            "key": c.key,
            "label": c.label,
            "examples": c.examples,
            "municipal_use": c.municipal_use,
            "severity_guidance": c.severity_guidance,
            "keywords": c.keywords,
            "active": c.active,
            "sort_order": c.sort_order,
        }
        for c in rows
    ]


@router.get("/teams")
async def staff_teams(
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    if not (principal.has(Perm.REPORTS_READ) or principal.has(Perm.ADMIN_MANAGE)):
        raise forbidden()
    rows = (
        await session.scalars(
            select(Team).where(Team.tenant_id == principal.tenant_id).order_by(Team.name)
        )
    ).all()
    return [
        {"id": str(t.id), "name": t.name, "description": t.description, "active": t.active}
        for t in rows
    ]
