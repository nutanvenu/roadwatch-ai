import io
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

TEST_DB = os.environ.get("TEST_DATABASE_NAME", "roadwatch_test")
_BASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://roadwatch:roadwatch@localhost:5433/roadwatch"
)
os.environ["DATABASE_URL"] = _BASE_URL.rsplit("/", 1)[0] + f"/{TEST_DB}"
os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault("OBJECT_STORAGE_BUCKET", "roadwatch-test")
os.environ["FEATURE_REAL_NOTIFICATIONS"] = "false"
os.environ["DEMO_MODE"] = "true"

import asyncpg  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import storage  # noqa: E402
from app.db import get_sessionmaker  # noqa: E402
from app.main import app  # noqa: E402
from app.rate_limit import limiter  # noqa: E402
from app.seed import SeededTenant, demo_password, seed_tenant  # noqa: E402

API_DIR = Path(__file__).resolve().parents[1]


async def _recreate_database() -> None:
    admin_dsn = _BASE_URL.replace("+asyncpg", "")
    conn = await asyncpg.connect(admin_dsn)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
async def database() -> AsyncIterator[None]:
    await _recreate_database()
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_DIR,
        check=True,
        env=os.environ.copy(),
        capture_output=True,
    )
    await storage.ensure_bucket()
    yield


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    limiter.reset()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def make_tenant(notifications_enabled: bool = True) -> SeededTenant:
    slug = f"t-{uuid.uuid4().hex[:10]}"
    async with get_sessionmaker()() as session:
        seeded = await seed_tenant(
            session, slug, f"Test Town {slug}", notifications_enabled=notifications_enabled
        )
        await session.commit()
    return seeded


@pytest.fixture
async def tenant() -> SeededTenant:
    return await make_tenant()


@pytest.fixture
async def other_tenant() -> SeededTenant:
    return await make_tenant()


def email(seeded: SeededTenant, handle: str) -> str:
    return f"{handle}@{seeded.tenant.slug}.roadwatch.test"


async def login(client: AsyncClient, seeded: SeededTenant, handle: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login",
        json={
            "email": email(seeded, handle),
            "password": demo_password(),
            "tenant": seeded.tenant.slug,
        },
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def public_headers(seeded: SeededTenant, **extra: str) -> dict[str, str]:
    return {"X-RoadWatch-Tenant": seeded.tenant.slug, **extra}


def report_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "category_key": "parking_obstruction",
        "description": "Vehicle parked across the curb ramp at the corner near the crosswalk.",
        "location": {"method": "map_pin", "latitude": 43.6525, "longitude": -79.383},
        "privacy_notice_version": "v1.0",
        "acknowledged": True,
    }
    payload.update(overrides)
    return payload


def jpeg_bytes(
    size: tuple[int, int] = (640, 480),
    color: tuple[int, int, int] = (90, 120, 150),
    exif: bool = False,
) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    if exif:
        meta = Image.Exif()
        meta[0x010F] = "SyntheticCameraMaker"
        meta[0x0110] = "SyntheticModel"
        meta[0x8825] = {2: (43.0, 39.0, 9.0), 1: "N"}
        image.save(buffer, "JPEG", exif=meta.tobytes())
    else:
        image.save(buffer, "JPEG")
    return buffer.getvalue()


async def create_report(
    client: AsyncClient,
    seeded: SeededTenant,
    *,
    image: bool = False,
    submit: bool = True,
    **overrides: Any,
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/public/reports", json=report_payload(**overrides), headers=public_headers(seeded)
    )
    assert response.status_code == 201, response.text
    created = response.json()
    upload = public_headers(seeded, **{"X-Upload-Token": created["upload_token"]})
    if image:
        r = await client.post(
            f"/api/v1/public/reports/{created['reference']}/evidence",
            files={"file": ("photo.jpg", jpeg_bytes(), "image/jpeg")},
            headers=upload,
        )
        assert r.status_code == 201, r.text
    if submit:
        r = await client.post(
            f"/api/v1/public/reports/{created['reference']}/submit", headers=upload
        )
        assert r.status_code == 200, r.text
    return created


async def report_id(client: AsyncClient, headers: dict[str, str], reference: str) -> str:
    r = await client.get("/api/v1/staff/reports", params={"q": reference}, headers=headers)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    return str(items[0]["id"])
