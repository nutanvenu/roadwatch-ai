import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record
from ..db import get_session
from ..defaults import RECIPIENT_PLACEHOLDER
from ..deps import Principal, current_principal, require
from ..errors import ApiError, forbidden, not_found
from ..models import Category, Notification, NotificationSandboxLog, NotificationTemplate, Report
from ..notifications import NotificationStatus as N
from ..notifications import (
    ensure_transition,
    real_notifications_requested,
    reject_real_send,
    render,
)
from ..rbac import Perm
from .schemas import DecisionIn, NotificationDraftIn, SendIn
from .staff import load_report

router = APIRouter(prefix="/api/v1/staff", tags=["notifications"])
DRAFTABLE_REPORT_STATUSES = {"in_review", "accepted_for_routing", "assigned", "resolved"}


def _uuid(value: str, resource: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise not_found(resource) from exc


def _can_view(principal: Principal) -> None:
    if not (
        principal.has(Perm.NOTIFICATIONS_DRAFT)
        or principal.has(Perm.NOTIFICATIONS_APPROVE)
        or principal.has(Perm.AUDIT_READ)
    ):
        raise forbidden()


async def _serialize(session: AsyncSession, n: Notification) -> dict[str, Any]:
    report = await session.get(Report, n.report_id)
    logs = (
        await session.scalars(
            select(NotificationSandboxLog)
            .where(NotificationSandboxLog.notification_id == n.id)
            .order_by(NotificationSandboxLog.simulated_at)
        )
    ).all()
    return {
        "id": str(n.id),
        "report_id": str(n.report_id),
        "report_reference": report.public_reference if report else None,
        "template_id": str(n.template_id),
        "template_version": n.template_version,
        "status": n.status,
        "preview": n.preview,
        "recipient": n.recipient_placeholder,
        "created_by": str(n.created_by),
        "approver_id": str(n.approver_id) if n.approver_id else None,
        "approved_at": n.approved_at,
        "decision_reason": n.decision_reason,
        "created_at": n.created_at,
        "updated_at": n.updated_at,
        "sandbox": True,
        "real_delivery_available": False,
        "simulated_log": [
            {
                "id": str(log.id),
                "outcome": log.outcome,
                "message": log.rendered_message,
                "simulated_at": log.simulated_at,
                "simulated_by": str(log.simulated_by),
            }
            for log in logs
        ],
    }


async def _load(session: AsyncSession, principal: Principal, notification_id: str) -> Notification:
    n = await session.scalar(
        select(Notification).where(
            Notification.id == _uuid(notification_id, "Notification"),
            Notification.tenant_id == principal.tenant_id,
        )
    )
    if n is None:
        raise not_found("Notification")
    return n


@router.get("/notifications/config")
async def sandbox_config(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    _can_view(principal)
    enabled = bool(principal.tenant.config_json.get("notifications_enabled", False))
    return {
        "sandbox_enabled": enabled,
        "system_status": "enabled-sandbox" if enabled else N.DISABLED.value,
        "real_notifications": False,
        "real_notifications_requested_by_environment": real_notifications_requested(),
        "statement": "Sandbox only. No message is delivered to any person. No vehicle-owner "
        "lookup or plate-based messaging exists.",
    }


@router.get("/notifications/templates")
async def templates(
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    _can_view(principal)
    rows = (
        await session.scalars(
            select(NotificationTemplate).where(
                NotificationTemplate.tenant_id == principal.tenant_id
            )
        )
    ).all()
    return [
        {
            "id": str(t.id),
            "key": t.key,
            "name": t.name,
            "body": t.body,
            "version": t.version,
            "approved": t.approved,
        }
        for t in rows
    ]


@router.get("/notifications")
async def list_notifications(
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_session),
    status_filter: str | None = Query(default=None, alias="status", max_length=40),
) -> list[dict[str, Any]]:
    _can_view(principal)
    query = select(Notification).where(Notification.tenant_id == principal.tenant_id)
    if status_filter:
        query = query.where(Notification.status == status_filter)
    rows = (await session.scalars(query.order_by(Notification.created_at.desc()).limit(200))).all()
    return [await _serialize(session, n) for n in rows]


@router.get("/notifications/{notification_id}")
async def get_notification(
    notification_id: str,
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _can_view(principal)
    return await _serialize(session, await _load(session, principal, notification_id))


@router.post("/reports/{report_id}/notifications", status_code=201)
async def draft_notification(
    report_id: str,
    payload: NotificationDraftIn,
    principal: Principal = Depends(require(Perm.NOTIFICATIONS_DRAFT)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if not principal.tenant.config_json.get("notifications_enabled", False):
        raise ApiError(
            409,
            "NOTIFICATIONS_DISABLED",
            "The notification sandbox is disabled for this municipality",
        )
    report = await load_report(session, principal, report_id)
    if report.status not in DRAFTABLE_REPORT_STATUSES:
        raise ApiError(
            409, "REPORT_NOT_REVIEWED", "Drafts can only be created after human review has begun"
        )
    template = await session.scalar(
        select(NotificationTemplate).where(
            NotificationTemplate.id == _uuid(payload.template_id, "Template"),
            NotificationTemplate.tenant_id == principal.tenant_id,
        )
    )
    if template is None:
        raise not_found("Template")
    if not template.approved:
        raise ApiError(409, "TEMPLATE_NOT_APPROVED", "Only approved templates can be used")
    category = await session.get(Category, report.category_id) if report.category_id else None
    preview = render(
        template.body,
        municipality_name=principal.tenant.name,
        category_label=category.label if category else "Other / unknown",
        general_area="in the general area of the report",
    )
    n = Notification(
        tenant_id=principal.tenant_id,
        report_id=report.id,
        template_id=template.id,
        template_version=template.version,
        status=N.DRAFT,
        preview=preview,
        recipient_placeholder=RECIPIENT_PLACEHOLDER,
        created_by=principal.user.id,
    )
    session.add(n)
    await session.flush()
    await record(
        session,
        principal.actor,
        "notification.drafted",
        "notification",
        n.id,
        {"report_id": str(report.id), "template_version": template.version},
    )
    await session.commit()
    return await _serialize(session, n)


async def _transition(
    session: AsyncSession,
    principal: Principal,
    n: Notification,
    target: N,
    action: str,
    reason: str | None = None,
) -> dict[str, Any]:
    ensure_transition(n.status, target)
    previous = n.status
    n.status = target
    n.updated_at = datetime.now(UTC)
    if reason:
        n.decision_reason = reason
    await record(
        session,
        principal.actor,
        f"notification.{action}",
        "notification",
        n.id,
        {"report_id": str(n.report_id), "from": previous, "to": target.value},
    )
    await session.commit()
    return await _serialize(session, n)


@router.post("/notifications/{notification_id}/submit")
async def submit_for_approval(
    notification_id: str,
    principal: Principal = Depends(require(Perm.NOTIFICATIONS_DRAFT)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    n = await _load(session, principal, notification_id)
    return await _transition(session, principal, n, N.PENDING_SUPERVISOR_APPROVAL, "submitted")


@router.post("/notifications/{notification_id}/approve")
async def approve(
    notification_id: str,
    payload: DecisionIn,
    principal: Principal = Depends(require(Perm.NOTIFICATIONS_APPROVE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    n = await _load(session, principal, notification_id)
    if n.created_by == principal.user.id:
        raise ApiError(
            403, "SEPARATION_OF_DUTIES", "A different supervisor must approve a draft you created"
        )
    ensure_transition(n.status, N.APPROVED_SANDBOX)
    n.approver_id = principal.user.id
    n.approved_at = datetime.now(UTC)
    return await _transition(session, principal, n, N.APPROVED_SANDBOX, "approved", payload.reason)


@router.post("/notifications/{notification_id}/reject")
async def reject(
    notification_id: str,
    payload: DecisionIn,
    principal: Principal = Depends(require(Perm.NOTIFICATIONS_APPROVE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if not (payload.reason or "").strip():
        raise ApiError(
            422,
            "REASON_REQUIRED",
            "A reason is required to reject a draft",
            [{"field": "reason", "message": "Required"}],
        )
    n = await _load(session, principal, notification_id)
    if n.status != N.PENDING_SUPERVISOR_APPROVAL:
        raise ApiError(
            409,
            "INVALID_NOTIFICATION_TRANSITION",
            "Only drafts pending supervisor approval can be rejected",
        )
    n.approver_id = principal.user.id
    return await _transition(session, principal, n, N.CANCELLED, "rejected", payload.reason)


@router.post("/notifications/{notification_id}/cancel")
async def cancel(
    notification_id: str,
    payload: DecisionIn,
    principal: Principal = Depends(require(Perm.NOTIFICATIONS_DRAFT)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    n = await _load(session, principal, notification_id)
    return await _transition(session, principal, n, N.CANCELLED, "cancelled", payload.reason)


@router.post("/notifications/{notification_id}/send-simulated")
async def send_simulated(
    notification_id: str,
    payload: SendIn,
    principal: Principal = Depends(require(Perm.NOTIFICATIONS_APPROVE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    n = await _load(session, principal, notification_id)
    ensure_transition(n.status, N.SENT_SIMULATED)
    session.add(
        NotificationSandboxLog(
            tenant_id=principal.tenant_id,
            notification_id=n.id,
            rendered_message=n.preview,
            outcome=f"simulated:{payload.channel}:not_delivered",
            simulated_by=principal.user.id,
        )
    )
    n.provider_ref = f"sandbox-{uuid.uuid4().hex[:12]}"
    return await _transition(session, principal, n, N.SENT_SIMULATED, "sent_simulated")


@router.post("/notifications/{notification_id}/send")
async def send_real(
    notification_id: str,
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Real delivery endpoint: always rejected, regardless of configuration or role."""
    _can_view(principal)
    n = await _load(session, principal, notification_id)
    await record(
        session,
        principal.actor,
        "notification.real_send_rejected",
        "notification",
        n.id,
        {"flag_requested": real_notifications_requested()},
    )
    await session.commit()
    raise reject_real_send()
