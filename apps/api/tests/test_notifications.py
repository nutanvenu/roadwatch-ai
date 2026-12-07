import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.db import get_sessionmaker
from app.models import AuditEvent
from app.seed import SeededTenant

from .conftest import create_report, login, make_tenant, report_id


async def _reviewed_report(client: AsyncClient, tenant: SeededTenant) -> str:
    created = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, created["reference"])
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/actions", json={"action": "claim"}, headers=reviewer
    )
    assert r.status_code == 200
    return rid


async def _draft(client: AsyncClient, tenant: SeededTenant, rid: str, who: str) -> str:
    headers = await login(client, tenant, who)
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/notifications",
        json={"template_id": str(tenant.template.id)},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "draft"
    assert "SANDBOX" in body["preview"] and body["real_delivery_available"] is False
    assert "RECIPIENT NOT CONFIGURED" in body["recipient"]
    return str(body["id"])


async def test_full_sandbox_flow(client: AsyncClient, tenant: SeededTenant) -> None:
    rid = await _reviewed_report(client, tenant)
    nid = await _draft(client, tenant, rid, "reviewer")
    reviewer = await login(client, tenant, "reviewer")
    supervisor = await login(client, tenant, "supervisor")
    base = f"/api/v1/staff/notifications/{nid}"
    r = await client.post(f"{base}/send-simulated", json={}, headers=supervisor)
    assert r.status_code == 409
    assert (await client.post(f"{base}/submit", headers=reviewer)).json()["status"] == (
        "pending_supervisor_approval"
    )
    assert (await client.post(f"{base}/approve", json={}, headers=reviewer)).status_code == 403
    r = await client.post(f"{base}/approve", json={}, headers=supervisor)
    assert r.json()["status"] == "approved-sandbox"
    r = await client.post(f"{base}/send-simulated", json={"channel": "sms"}, headers=supervisor)
    assert r.status_code == 200
    assert r.json()["status"] == "sent-simulated"
    assert r.json()["simulated_log"][0]["outcome"] == "simulated:sms:not_delivered"


async def test_neutral_message_without_plate(client: AsyncClient, tenant: SeededTenant) -> None:
    rid = await _reviewed_report(client, tenant)
    supervisor = await login(client, tenant, "supervisor")
    await client.patch(
        f"/api/v1/staff/reports/{rid}", json={"plate_text": "SYN777"}, headers=supervisor
    )
    nid = await _draft(client, tenant, rid, "reviewer")
    body = (await client.get(f"/api/v1/staff/notifications/{nid}", headers=supervisor)).json()
    preview = body["preview"].lower()
    assert "syn777" not in preview
    for banned in ("offender", "guilty", "violation confirmed", "fine issued"):
        assert banned not in preview


async def test_separation_of_duties(client: AsyncClient, tenant: SeededTenant) -> None:
    rid = await _reviewed_report(client, tenant)
    nid = await _draft(client, tenant, rid, "supervisor")
    supervisor = await login(client, tenant, "supervisor")
    await client.post(f"/api/v1/staff/notifications/{nid}/submit", headers=supervisor)
    r = await client.post(f"/api/v1/staff/notifications/{nid}/approve", json={}, headers=supervisor)
    assert r.status_code == 403 and r.json()["code"] == "SEPARATION_OF_DUTIES"
    other = await login(client, tenant, "supervisor2")
    r = await client.post(f"/api/v1/staff/notifications/{nid}/reject", json={}, headers=other)
    assert r.status_code == 422
    r = await client.post(
        f"/api/v1/staff/notifications/{nid}/reject",
        json={"reason": "Wording should be reviewed"},
        headers=other,
    )
    assert r.json()["status"] == "cancelled"


async def test_real_send_always_rejected(
    client: AsyncClient, tenant: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    rid = await _reviewed_report(client, tenant)
    nid = await _draft(client, tenant, rid, "reviewer")
    supervisor = await login(client, tenant, "supervisor")
    url = f"/api/v1/staff/notifications/{nid}/send"
    r = await client.post(url, headers=supervisor)
    assert r.status_code == 403 and r.json()["code"] == "REAL_NOTIFICATIONS_DISABLED"

    # Flip the flag at runtime both on the cached settings object and in the environment.
    monkeypatch.setenv("FEATURE_REAL_NOTIFICATIONS", "true")
    object.__setattr__(get_settings(), "feature_real_notifications", True)
    try:
        r = await client.post(url, headers=supervisor)
        assert r.status_code == 403 and r.json()["code"] == "REAL_NOTIFICATIONS_DISABLED"
        cfg = (await client.get("/api/v1/staff/notifications/config", headers=supervisor)).json()
        assert cfg["real_notifications"] is False
    finally:
        object.__setattr__(get_settings(), "feature_real_notifications", False)
    async with get_sessionmaker()() as session:
        events = (
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant.tenant.id,
                    AuditEvent.action == "notification.real_send_rejected",
                )
            )
        ).all()
    assert len(events) == 2


async def test_disabled_sandbox(client: AsyncClient) -> None:
    tenant = await make_tenant(notifications_enabled=False)
    rid = await _reviewed_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/notifications",
        json={"template_id": str(tenant.template.id)},
        headers=reviewer,
    )
    assert r.status_code == 409 and r.json()["code"] == "NOTIFICATIONS_DISABLED"
    cfg = (await client.get("/api/v1/staff/notifications/config", headers=reviewer)).json()
    assert cfg["system_status"] == "disabled"


async def test_draft_requires_human_review(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, created["reference"])
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/notifications",
        json={"template_id": str(tenant.template.id)},
        headers=reviewer,
    )
    assert r.status_code == 409 and r.json()["code"] == "REPORT_NOT_REVIEWED"


async def test_template_with_plate_placeholder_rejected(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    admin = await login(client, tenant, "admin")
    r = await client.post(
        "/api/v1/admin/notification-templates",
        json={
            "name": "Bad",
            "body": "Hello owner of {plate_text}, please move your car.",
            "approved": True,
        },
        headers=admin,
    )
    assert r.status_code == 422 and r.json()["code"] == "TEMPLATE_NOT_ALLOWED"
