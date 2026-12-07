from httpx import AsyncClient

from app.seed import SeededTenant

from .conftest import create_report, login, public_headers, report_id


async def test_tenant_isolation(
    client: AsyncClient, tenant: SeededTenant, other_tenant: SeededTenant
) -> None:
    mine = await create_report(client, tenant)
    theirs = await create_report(client, other_tenant)
    me = await login(client, tenant, "supervisor")
    them = await login(client, other_tenant, "supervisor")
    their_id = await report_id(client, them, theirs["reference"])

    listing = (await client.get("/api/v1/staff/reports", headers=me)).json()["items"]
    assert [i["reference"] for i in listing] == [mine["reference"]]
    for method, path, body in [
        ("GET", f"/api/v1/staff/reports/{their_id}", None),
        ("PATCH", f"/api/v1/staff/reports/{their_id}", {"description": "Cross tenant edit try"}),
        ("POST", f"/api/v1/staff/reports/{their_id}/actions", {"action": "claim"}),
        ("GET", f"/api/v1/staff/reports/{their_id}/contact", None),
    ]:
        r = await client.request(method, path, json=body, headers=me)
        assert r.status_code == 404, path

    own_id = await report_id(client, me, mine["reference"])
    r = await client.post(
        f"/api/v1/staff/reports/{own_id}/actions", json={"action": "accept_for_routing"}, headers=me
    )
    assert r.status_code == 200
    r = await client.post(
        f"/api/v1/staff/reports/{own_id}/assign",
        json={"team_id": str(other_tenant.teams[0].id)},
        headers=me,
    )
    assert r.status_code == 404

    receipt = await client.get(
        f"/api/v1/public/reports/{theirs['reference']}/receipt",
        headers=public_headers(tenant, **{"X-Receipt-Token": theirs["receipt_token"]}),
    )
    assert receipt.status_code == 404

    audit = (
        await client.get(
            "/api/v1/admin/audit-events?limit=200", headers=await login(client, tenant, "auditor")
        )
    ).json()["items"]
    assert audit and all(e["tenant_id"] == str(tenant.tenant.id) for e in audit)

    summary = (await client.get("/api/v1/staff/analytics/summary", headers=me)).json()
    assert summary["meta"]["tenant"] == tenant.tenant.slug


async def test_token_from_other_tenant_rejected_by_login(
    client: AsyncClient, tenant: SeededTenant, other_tenant: SeededTenant
) -> None:
    r = await client.post(
        "/api/v1/auth/login",
        json={
            "email": f"supervisor@{tenant.tenant.slug}.roadwatch.test",
            "password": "RoadWatch-demo-2026!",
            "tenant": other_tenant.tenant.slug,
        },
    )
    assert r.status_code == 401
