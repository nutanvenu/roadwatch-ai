import asyncio

from httpx import AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.db import get_sessionmaker
from app.models import Category
from app.redaction import csv_safe
from app.seed import SeededTenant

from .conftest import create_report, login, public_headers, report_id


async def test_unsubmitted_reports_hidden_from_staff(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    created = await create_report(client, tenant, submit=False)
    reviewer = await login(client, tenant, "reviewer")
    listed = await client.get(
        "/api/v1/staff/reports", params={"q": created["reference"]}, headers=reviewer
    )
    assert listed.json()["items"] == []
    dashboard = (await client.get("/api/v1/staff/dashboard", headers=reviewer)).json()
    assert "received" not in dashboard["by_status"]
    upload = public_headers(tenant, **{"X-Upload-Token": created["upload_token"]})
    submitted = await client.post(
        f"/api/v1/public/reports/{created['reference']}/submit", headers=upload
    )
    assert submitted.status_code == 200
    assert await report_id(client, reviewer, created["reference"])


async def test_address_text_requires_sensitive_scope(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    address = "123 Fictional Street, Demo Town"
    created = await create_report(
        client, tenant, location={"method": "address_text", "address_text": address}
    )
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, created["reference"])
    standard = await client.get(f"/api/v1/staff/reports/{rid}", headers=reviewer)
    assert address not in standard.text
    assert standard.json()["location"]["text"].startswith("Address provided (restricted")
    supervisor = await login(client, tenant, "supervisor")
    sensitive = await client.get(
        f"/api/v1/staff/reports/{rid}", params={"include_sensitive": "true"}, headers=supervisor
    )
    assert sensitive.json()["location"]["text"] == address
    corrected = "456 Placeholder Avenue, Demo Town"
    r = await client.patch(
        f"/api/v1/staff/reports/{rid}",
        json={"location_text": corrected, "reason": "Reporter clarified the block"},
        headers=supervisor,
    )
    assert r.status_code == 200, r.text
    standard = await client.get(f"/api/v1/staff/reports/{rid}", headers=reviewer)
    assert address not in standard.text and corrected not in standard.text


def test_csv_safe() -> None:
    for value in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx"):
        assert csv_safe(value) == "'" + value
    assert csv_safe("Parking") == "Parking"
    assert csv_safe(5) == 5


async def test_analytics_export_neutralizes_formulas(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    admin = await login(client, tenant, "admin")
    label = '=HYPERLINK("https://example.test","x")'
    r = await client.post(
        "/api/v1/admin/categories", json={"key": "formula_probe", "label": label}, headers=admin
    )
    assert r.status_code == 201, r.text
    await create_report(client, tenant, category_key="formula_probe")
    analyst = await login(client, tenant, "analyst")
    export = await client.get("/api/v1/staff/analytics/export.csv", headers=analyst)
    assert export.status_code == 200
    assert "'=HYPERLINK" in export.text
    assert not any(
        cell.startswith("=") for line in export.text.splitlines() for cell in line.split(",")
    )


async def test_oversized_upload_rejected_before_token_check(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    created = await create_report(client, tenant, submit=False)
    big = b"\0" * (get_settings().max_upload_bytes + 128 * 1024)
    r = await client.post(
        f"/api/v1/public/reports/{created['reference']}/evidence",
        files={"file": ("big.jpg", big, "image/jpeg")},
        headers=public_headers(tenant, **{"X-Upload-Token": "wrong"}),
    )
    assert r.status_code == 413
    assert r.json()["code"] == "FILE_TOO_LARGE"
    assert r.json()["request_id"]


async def test_concurrent_refresh_rotates_once(client: AsyncClient, tenant: SeededTenant) -> None:
    await login(client, tenant, "reviewer")
    results = await asyncio.gather(
        *(client.post("/api/v1/auth/refresh", headers={"X-RoadWatch-CSRF": "1"}) for _ in range(2))
    )
    assert sorted(r.status_code for r in results) == [200, 401]


async def test_concurrent_decisions_serialize(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    reviewer = await login(client, tenant, "reviewer")
    rid = await report_id(client, reviewer, created["reference"])
    for _ in range(20):
        detail = (await client.get(f"/api/v1/staff/reports/{rid}", headers=reviewer)).json()
        if detail["status"] == "awaiting_review":
            break
        await asyncio.sleep(0.1)
    results = await asyncio.gather(
        *(
            client.post(
                f"/api/v1/staff/reports/{rid}/actions", json={"action": "claim"}, headers=reviewer
            )
            for _ in range(2)
        )
    )
    assert sorted(r.status_code for r in results) == [200, 409]


async def test_category_update_preserves_omitted_fields(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    async with get_sessionmaker()() as session:
        before = await session.scalar(
            select(Category).where(
                Category.tenant_id == tenant.tenant.id, Category.key == "parking_obstruction"
            )
        )
        assert before is not None and before.keywords
        keywords, sort_order = list(before.keywords), before.sort_order
    admin = await login(client, tenant, "admin")
    r = await client.post(
        "/api/v1/admin/categories",
        json={"key": "parking_obstruction", "label": "Parking / curbside obstruction (renamed)"},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    async with get_sessionmaker()() as session:
        after = await session.scalar(
            select(Category).where(
                Category.tenant_id == tenant.tenant.id, Category.key == "parking_obstruction"
            )
        )
        assert after is not None
        assert after.label.endswith("(renamed)")
        assert after.keywords == keywords and after.sort_order == sort_order
