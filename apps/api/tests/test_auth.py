import pytest
from httpx import AsyncClient

from app.config import get_settings
from app.seed import SeededTenant

from .conftest import email, login


async def test_login_failure_is_generic(client: AsyncClient, tenant: SeededTenant) -> None:
    bad_pw = await client.post(
        "/api/v1/auth/login",
        json={
            "email": email(tenant, "reviewer"),
            "password": "wrong",
            "tenant": tenant.tenant.slug,
        },
    )
    unknown = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.test", "password": "wrong", "tenant": tenant.tenant.slug},
    )
    assert bad_pw.status_code == unknown.status_code == 401
    assert bad_pw.json()["message"] == unknown.json()["message"]


async def test_lockout(
    client: AsyncClient, tenant: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "login_max_failures", 3)
    for _ in range(3):
        await client.post(
            "/api/v1/auth/login",
            json={
                "email": email(tenant, "analyst"),
                "password": "wrong",
                "tenant": tenant.tenant.slug,
            },
        )
    r = await client.post(
        "/api/v1/auth/login",
        json={
            "email": email(tenant, "analyst"),
            "password": "RoadWatch-demo-2026!",
            "tenant": tenant.tenant.slug,
        },
    )
    assert r.status_code == 423


async def test_me_refresh_logout(client: AsyncClient, tenant: SeededTenant) -> None:
    headers = await login(client, tenant, "supervisor")
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    assert "municipal_supervisor" in me["roles"]
    assert "sensitive:evidence" in me["permissions"]
    assert (await client.post("/api/v1/auth/refresh")).status_code == 403
    refreshed = await client.post("/api/v1/auth/refresh", headers={"X-RoadWatch-CSRF": "1"})
    assert refreshed.status_code == 200, refreshed.text
    new_headers = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}
    # The old session was rotated out
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    assert (await client.post("/api/v1/auth/logout", headers=new_headers)).status_code == 204
    assert (await client.get("/api/v1/auth/me", headers=new_headers)).status_code == 401


async def test_staff_responses_not_cached(client: AsyncClient, tenant: SeededTenant) -> None:
    headers = await login(client, tenant, "reviewer")
    r = await client.get("/api/v1/staff/reports", headers=headers)
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-request-id"]
