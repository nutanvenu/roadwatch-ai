from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import AuditEvent, ReviewAction
from app.seed import SeededTenant

from .conftest import create_report, login, report_id

STAFF_ENDPOINTS = [
    ("GET", "/api/v1/staff/reports"),
    ("GET", "/api/v1/staff/dashboard"),
    ("GET", "/api/v1/staff/analytics/summary"),
    ("GET", "/api/v1/staff/notifications"),
    ("GET", "/api/v1/admin/audit-events"),
    ("GET", "/api/v1/admin/users"),
]


async def _audit(tenant: SeededTenant, action: str) -> list[AuditEvent]:
    async with get_sessionmaker()() as session:
        return list(
            (
                await session.scalars(
                    select(AuditEvent).where(
                        AuditEvent.tenant_id == tenant.tenant.id, AuditEvent.action == action
                    )
                )
            ).all()
        )


@pytest.mark.parametrize(("method", "path"), STAFF_ENDPOINTS)
async def test_staff_endpoints_require_auth(client: AsyncClient, method: str, path: str) -> None:
    r = await client.request(method, path)
    assert r.status_code == 401
    assert r.json()["code"] == "UNAUTHENTICATED"
    r = await client.request(method, path, headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401


async def test_role_matrix_403(client: AsyncClient, tenant: SeededTenant) -> None:
    analyst = await login(client, tenant, "analyst")
    reviewer = await login(client, tenant, "reviewer")
    auditor = await login(client, tenant, "auditor")
    admin = await login(client, tenant, "admin")
    assert (await client.get("/api/v1/staff/reports", headers=analyst)).status_code == 403
    assert (await client.get("/api/v1/staff/reports", headers=admin)).status_code == 403
    assert (
        await client.get("/api/v1/staff/analytics/summary", headers=reviewer)
    ).status_code == 403
    assert (await client.get("/api/v1/admin/users", headers=reviewer)).status_code == 403
    assert (await client.get("/api/v1/admin/audit-events", headers=reviewer)).status_code == 403
    assert (await client.get("/api/v1/admin/audit-events", headers=auditor)).status_code == 200
    assert (await client.get("/api/v1/staff/reports", headers=auditor)).status_code == 200


async def test_auditor_is_read_only(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    auditor = await login(client, tenant, "auditor")
    rid = await report_id(client, auditor, created["reference"])
    assert (await client.get(f"/api/v1/staff/reports/{rid}", headers=auditor)).status_code == 200
    for method, path, body in [
        ("PATCH", f"/api/v1/staff/reports/{rid}", {"description": "Changed description text."}),
        ("POST", f"/api/v1/staff/reports/{rid}/actions", {"action": "claim"}),
        ("POST", f"/api/v1/staff/reports/{rid}/assign", {"team_id": str(tenant.teams[0].id)}),
        ("POST", f"/api/v1/staff/reports/{rid}/analysis", None),
        ("POST", "/api/v1/admin/teams", {"name": "Auditor team"}),
    ]:
        r = await client.request(method, path, json=body, headers=auditor)
        assert r.status_code == 403, (path, r.text)


async def test_sensitive_view_requires_scope_and_is_audited(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    created = await create_report(client, tenant, image=True)
    reviewer = await login(client, tenant, "reviewer")
    supervisor = await login(client, tenant, "supervisor")
    rid = await report_id(client, reviewer, created["reference"])

    plain = (await client.get(f"/api/v1/staff/reports/{rid}", headers=reviewer)).json()
    assert plain["sensitive_view"] is False
    assert plain["location"]["precision"] == "generalized_~100m"
    assert "original_url" not in plain["evidence"][0]
    for candidate in plain["ai_analyses"][0]["output"]["plate_candidates"]:
        assert candidate["text"].startswith("[restricted")
    assert plain["ai_analyses"][0]["label"] == "AI suggestion"

    denied = await client.get(
        f"/api/v1/staff/reports/{rid}?include_sensitive=true", headers=reviewer
    )
    assert denied.status_code == 403
    assert await _audit(tenant, "report.sensitive_view_denied")

    sensitive = await client.get(
        f"/api/v1/staff/reports/{rid}?include_sensitive=true", headers=supervisor
    )
    assert sensitive.status_code == 200
    body = sensitive.json()
    assert body["location"]["latitude"] == 43.6525
    assert "X-Amz-Signature" in body["evidence"][0]["original_url"]
    assert "X-Amz-Expires=120" in body["evidence"][0]["original_url"]
    events = await _audit(tenant, "report.sensitive_viewed")
    assert len(events) == 1 and events[0].actor_id is not None


async def test_contact_requires_contact_scope(client: AsyncClient, tenant: SeededTenant) -> None:
    reporter = {
        "mode": "contact",
        "contact_type": "phone",
        "contact_value": "+1 555 010 0000",
        "contact_consent": True,
    }
    created = await create_report(client, tenant, reporter=reporter)
    reviewer = await login(client, tenant, "reviewer")
    supervisor = await login(client, tenant, "supervisor")
    rid = await report_id(client, reviewer, created["reference"])
    detail = (await client.get(f"/api/v1/staff/reports/{rid}", headers=reviewer)).json()
    assert detail["contact_available"] is True
    assert "555" not in str(detail)
    assert (
        await client.get(f"/api/v1/staff/reports/{rid}/contact", headers=reviewer)
    ).status_code == 403
    r = await client.get(f"/api/v1/staff/reports/{rid}/contact", headers=supervisor)
    assert r.status_code == 200 and r.json()["contact_value"] == "+1 555 010 0000"
    assert await _audit(tenant, "contact.viewed")


async def test_corrections_recorded_with_actor(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, created["reference"])
    r = await client.patch(
        f"/api/v1/staff/reports/{rid}",
        json={"category_key": "pedestrian_accessibility", "reason": "Ramp access affected"},
        headers=reviewer,
    )
    assert r.status_code == 200, r.text
    assert r.json()["category"]["key"] == "pedestrian_accessibility"
    async with get_sessionmaker()() as session:
        actions = (
            await session.scalars(
                select(ReviewAction).where(ReviewAction.tenant_id == tenant.tenant.id)
            )
        ).all()
    assert actions[0].actor_id == tenant.users["reviewer"].id
    assert actions[0].old_value == {"value": "parking_obstruction"}
    assert actions[0].created_at.tzinfo is not None
    plate = await client.patch(
        f"/api/v1/staff/reports/{rid}", json={"plate_text": "SYN 123"}, headers=reviewer
    )
    assert plate.status_code == 403
    supervisor = await login(client, tenant, "supervisor")
    plate = await client.patch(
        f"/api/v1/staff/reports/{rid}", json={"plate_text": "syn 123"}, headers=supervisor
    )
    assert plate.status_code == 200
    assert plate.json()["reviewed_plate_text"].startswith("[restricted")


async def _act(client: AsyncClient, rid: str, headers: dict[str, str], **body: Any) -> Any:
    return await client.post(f"/api/v1/staff/reports/{rid}/actions", json=body, headers=headers)


async def test_review_actions_and_reason_rules(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, created["reference"])
    assert (await _act(client, rid, reviewer, action="claim")).json()["status"] == "in_review"
    r = await _act(client, rid, reviewer, action="insufficient_evidence")
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"
    r = await _act(client, rid, reviewer, action="request_information", reason="Need angle")
    assert r.status_code == 409 and r.json()["code"] == "NO_CONTACT_CHANNEL"
    r = await _act(client, rid, reviewer, action="resolve", reason="done")
    assert r.status_code == 409 and r.json()["code"] == "INVALID_STATUS_TRANSITION"
    r = await _act(
        client,
        rid,
        reviewer,
        action="insufficient_evidence",
        reason="Photo does not show the location",
    )
    assert r.status_code == 200 and r.json()["status"] == "insufficient_evidence"


async def test_duplicate_requires_valid_link(client: AsyncClient, tenant: SeededTenant) -> None:
    first = await create_report(client, tenant)
    second = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, second["reference"])
    r = await _act(client, rid, reviewer, action="mark_duplicate")
    assert r.status_code == 422
    r = await _act(
        client, rid, reviewer, action="mark_duplicate", duplicate_of_reference=second["reference"]
    )
    assert r.status_code == 422
    r = await _act(
        client, rid, reviewer, action="mark_duplicate", duplicate_of_reference=first["reference"]
    )
    assert r.status_code == 200
    assert r.json()["duplicate_of"]["reference"] == first["reference"]


async def test_assignment_flow(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    supervisor = await login(client, tenant, "supervisor")
    rid = await report_id(client, reviewer, created["reference"])
    team = str(tenant.teams[0].id)
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/assign", json={"team_id": team}, headers=supervisor
    )
    assert r.status_code == 409  # must be accepted for routing first
    await _act(client, rid, reviewer, action="accept_for_routing")
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/assign", json={"team_id": team}, headers=reviewer
    )
    assert r.status_code == 403
    r = await client.post(
        f"/api/v1/staff/reports/{rid}/assign", json={"team_id": team}, headers=supervisor
    )
    assert r.status_code == 200
    assert r.json()["status"] == "assigned"
    assert r.json()["assigned_team"]["id"] == team


async def test_queue_filters_and_cursor_pagination(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    for _ in range(5):
        await create_report(client, tenant)
    await create_report(
        client,
        tenant,
        category_key="road_infrastructure",
        description="Large pothole in the right lane near the overpass.",
    )
    reviewer = await login(client, tenant, "reviewer")
    seen: list[str] = []
    cursor = None
    for _ in range(10):
        params: dict[str, Any] = {"limit": 2, "sort": "newest"}
        if cursor:
            params["cursor"] = cursor
        page = (await client.get("/api/v1/staff/reports", params=params, headers=reviewer)).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 6 and len(set(seen)) == 6
    r = await client.get(
        "/api/v1/staff/reports", params={"category": "road_infrastructure"}, headers=reviewer
    )
    assert len(r.json()["items"]) == 1
    r = await client.get("/api/v1/staff/reports", params={"status": "bogus"}, headers=reviewer)
    assert r.status_code == 422
    r = await client.get("/api/v1/staff/reports", params={"cursor": "!!!"}, headers=reviewer)
    assert r.status_code == 400


async def test_sql_injection_in_query_is_inert(client: AsyncClient, tenant: SeededTenant) -> None:
    await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    for q in ("' OR 1=1 --", "%' OR '1'='1", "_"):
        r = await client.get("/api/v1/staff/reports", params={"q": q}, headers=reviewer)
        assert r.status_code == 200
        assert r.json()["items"] == []
    r = await client.get("/api/v1/staff/reports/1%20OR%201=1", headers=reviewer)
    assert r.status_code == 404


async def test_ai_never_dispositions(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(
        client,
        tenant,
        category_key="emergency_access",
        description="Car parked in the fire route beside the hydrant.",
    )
    supervisor = await login(client, tenant, "supervisor")
    rid = await report_id(client, supervisor, created["reference"])
    detail = (await client.get(f"/api/v1/staff/reports/{rid}", headers=supervisor)).json()
    assert detail["status"] == "awaiting_review"
    assert detail["priority"] == "elevated"
    rerun = await client.post(f"/api/v1/staff/reports/{rid}/analysis", headers=supervisor)
    assert rerun.json()["status"] == "awaiting_review"
    assert len(rerun.json()["ai_analyses"]) == 2
