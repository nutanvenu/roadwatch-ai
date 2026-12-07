import json

from httpx import AsyncClient

from app.seed import SeededTenant

from .conftest import create_report, login


async def test_small_cell_suppression_api(client: AsyncClient, tenant: SeededTenant) -> None:
    for _ in range(6):
        await create_report(client, tenant)
    for _ in range(2):
        await create_report(
            client,
            tenant,
            category_key="road_infrastructure",
            description="Pothole near the overpass, lane marking faded.",
            location={"method": "map_pin", "latitude": 43.70, "longitude": -79.30},
        )
    for _ in range(5):
        await create_report(
            client,
            tenant,
            category_key="school_zone_safety",
            description="Vehicles stopping in the school zone drop-off area.",
        )
    analyst = await login(client, tenant, "analyst")
    r = await client.get("/api/v1/staff/analytics/summary", headers=analyst)
    assert r.status_code == 200
    body = r.json()
    cells = {c["key"]: c for c in body["by_category"]}
    assert cells["parking_obstruction"]["count"] == 6
    assert cells["road_infrastructure"]["count"] is None
    assert cells["road_infrastructure"]["suppressed"] is True
    # complementary suppression hides the next-smallest visible category
    assert cells["school_zone_safety"]["count"] is None
    assert body["total_reports"] == 13
    assert any("not verified incidents" in c for c in body["meta"]["caveats"])

    m = (await client.get("/api/v1/staff/analytics/map", headers=analyst)).json()
    assert m["suppressed_cells"] >= 1
    for cell in m["cells"]:
        assert cell["count"] >= 5
        assert len(str(cell["center"][0]).split(".")[1]) <= 5

    data = [{k: v for k, v in body.items() if k != "meta"}, m["cells"]]
    raw = json.dumps(data)
    for leak in ("curb ramp", "Pothole", "SYN", "@", "description", "plate", "contact"):
        assert leak not in raw, leak


async def test_trends_and_export_permissions(client: AsyncClient, tenant: SeededTenant) -> None:
    for _ in range(5):
        await create_report(client, tenant)
    analyst = await login(client, tenant, "analyst")
    supervisor = await login(client, tenant, "supervisor")
    trends = await client.get("/api/v1/staff/analytics/trends", headers=supervisor)
    assert trends.status_code == 200 and trends.json()["weekly"]
    assert (
        await client.get("/api/v1/staff/analytics/export.csv", headers=supervisor)
    ).status_code == 403
    export = await client.get("/api/v1/staff/analytics/export.csv", headers=analyst)
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert "not verified incidents" in export.text
    bad = await client.get(
        "/api/v1/staff/analytics/summary",
        params={"date_from": "2026-01-02T00:00:00Z", "date_to": "2026-01-01T00:00:00Z"},
        headers=analyst,
    )
    assert bad.status_code == 422
