import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db import get_sessionmaker
from app.models import AuditEvent
from app.seed import SeededTenant

from .conftest import create_report, login, report_id


async def test_role_escalation_denied(client: AsyncClient, tenant: SeededTenant) -> None:
    reviewer = await login(client, tenant, "reviewer")
    admin = await login(client, tenant, "admin")
    own_id = str(tenant.users["reviewer"].id)
    r = await client.put(
        f"/api/v1/admin/users/{own_id}/roles",
        json={"roles": ["platform_administrator"]},
        headers=reviewer,
    )
    assert r.status_code == 403
    admin_id = str(tenant.users["admin"].id)
    r = await client.put(
        f"/api/v1/admin/users/{admin_id}/roles",
        json={"roles": ["platform_administrator", "sensitive_evidence_viewer"]},
        headers=admin,
    )
    assert r.status_code == 403
    r = await client.put(
        f"/api/v1/admin/users/{own_id}/roles", json={"roles": ["superuser"]}, headers=admin
    )
    assert r.status_code == 422
    r = await client.put(
        f"/api/v1/admin/users/{own_id}/roles",
        json={"roles": ["intake_reviewer", "contact_viewer"]},
        headers=admin,
    )
    assert r.status_code == 200 and r.json()["roles"] == ["contact_viewer", "intake_reviewer"]
    # Extra JSON fields cannot smuggle roles or tenant changes.
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": "x@example.test", "password": "x", "roles": ["platform_administrator"]},
    )
    assert r.status_code == 422


async def test_admin_user_lifecycle(client: AsyncClient, tenant: SeededTenant) -> None:
    admin = await login(client, tenant, "admin")
    r = await client.post(
        "/api/v1/admin/users",
        json={
            "email": "new.reviewer@example.test",
            "display_name": "New Reviewer",
            "password": "A-long-demo-password-1",
            "roles": ["intake_reviewer"],
        },
        headers=admin,
    )
    assert r.status_code == 201
    uid = r.json()["id"]
    r = await client.patch(f"/api/v1/admin/users/{uid}", json={"status": "disabled"}, headers=admin)
    assert r.json()["status"] == "disabled"
    r = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "new.reviewer@example.test",
            "password": "A-long-demo-password-1",
            "tenant": tenant.tenant.slug,
        },
    )
    assert r.status_code == 401


async def test_audit_redaction(client: AsyncClient, tenant: SeededTenant) -> None:
    reporter = {
        "mode": "contact",
        "contact_type": "email",
        "contact_value": "redact.me@example.test",
        "contact_consent": True,
    }
    created = await create_report(
        client,
        tenant,
        image=True,
        reporter=reporter,
        description="Car SYNPLATE9 parked on the curb ramp area.",
    )
    supervisor = await login(client, tenant, "supervisor")
    rid = await report_id(client, supervisor, created["reference"])
    await client.patch(
        f"/api/v1/staff/reports/{rid}", json={"plate_text": "SYN 4455"}, headers=supervisor
    )
    await client.get(f"/api/v1/staff/reports/{rid}?include_sensitive=true", headers=supervisor)
    await client.get(f"/api/v1/staff/reports/{rid}/contact", headers=supervisor)
    async with get_sessionmaker()() as session:
        events = (
            await session.scalars(
                select(AuditEvent).where(AuditEvent.tenant_id == tenant.tenant.id)
            )
        ).all()
    raw = json.dumps([e.metadata_json for e in events])
    for leak in (
        "redact.me",
        "SYN 4455",
        "SYNPLATE9",
        "X-Amz-Signature",
        "43.6525",
        created["receipt_token"],
        created["upload_token"],
    ):
        assert leak not in raw, leak
    actions = {e.action for e in events}
    assert {
        "report.created",
        "evidence.uploaded",
        "ai.analysis_completed",
        "report.corrected",
        "report.sensitive_viewed",
        "contact.viewed",
    } <= actions


async def test_audit_is_append_only_and_chained(client: AsyncClient, tenant: SeededTenant) -> None:
    await create_report(client, tenant)
    auditor = await login(client, tenant, "auditor")
    verify = (await client.get("/api/v1/admin/audit-events/verify", headers=auditor)).json()
    assert verify["valid"] is True and verify["checked"] >= 1
    async with get_sessionmaker()() as session:
        with pytest.raises(DBAPIError):
            await session.execute(text("UPDATE audit_events SET action = 'tampered'"))
        await session.rollback()
        with pytest.raises(DBAPIError):
            await session.execute(text("DELETE FROM audit_events"))
        await session.rollback()
    page = (
        await client.get("/api/v1/admin/audit-events", params={"limit": 1}, headers=auditor)
    ).json()
    assert page["next_cursor"]
    nxt = (
        await client.get(
            "/api/v1/admin/audit-events",
            params={"limit": 1, "cursor": page["next_cursor"]},
            headers=auditor,
        )
    ).json()
    assert nxt["items"][0]["id"] != page["items"][0]["id"]
    export = await client.get("/api/v1/admin/audit-events/export.csv", headers=auditor)
    assert export.status_code == 200
    admin = await login(client, tenant, "admin")
    assert (
        await client.get("/api/v1/admin/audit-events/export.csv", headers=admin)
    ).status_code == 403


async def test_admin_lists(client: AsyncClient, tenant: SeededTenant) -> None:
    admin = await login(client, tenant, "admin")
    reviewer = await login(client, tenant, "reviewer")
    for path in ("categories", "teams", "notification-templates"):
        ok = await client.get(f"/api/v1/admin/{path}", headers=admin)
        assert ok.status_code == 200 and ok.json()
        assert (await client.get(f"/api/v1/admin/{path}", headers=reviewer)).status_code == 403
