import io
import uuid

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select

from app import storage
from app.config import get_settings
from app.db import get_sessionmaker
from app.models import AIAnalysis, EvidenceAsset, Report, ReporterContact
from app.seed import SeededTenant

from .conftest import create_report, jpeg_bytes, public_headers, report_payload


async def _report(reference: str) -> Report:
    async with get_sessionmaker()() as session:
        report = await session.scalar(select(Report).where(Report.public_reference == reference))
        assert report is not None
        return report


async def test_public_config_has_required_wording(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    r = await client.get("/api/v1/public/config", headers=public_headers(tenant))
    body = r.json()
    assert "You can submit without providing your identity" in body["privacy_notice"]
    assert "911" in body["emergency_notice"]
    assert body["demo_mode"] is True
    text = str(body).lower()
    for forbidden in ("anonymous guaranteed", "completely anonymous", "fully anonymous"):
        assert forbidden not in text


async def test_anonymous_report_has_no_contact(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    assert created["reference"].startswith("RW-")
    assert "not mean the issue has been verified" in created["message"]
    report = await _report(created["reference"])
    assert report.reporter_mode == "anonymous"
    async with get_sessionmaker()() as session:
        contacts = (
            await session.scalars(
                select(ReporterContact).where(ReporterContact.report_id == report.id)
            )
        ).all()
    assert contacts == []


async def test_optional_contact_stored_separately_and_encrypted(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    reporter = {
        "mode": "contact",
        "contact_type": "email",
        "contact_value": "synthetic.person@example.test",
        "contact_consent": True,
    }
    created = await create_report(client, tenant, reporter=reporter)
    report = await _report(created["reference"])
    async with get_sessionmaker()() as session:
        contact = await session.scalar(
            select(ReporterContact).where(ReporterContact.report_id == report.id)
        )
    assert contact is not None
    assert "synthetic.person" not in contact.encrypted_contact
    assert "synthetic.person" not in report.description


async def test_contact_requires_consent(client: AsyncClient, tenant: SeededTenant) -> None:
    reporter = {"mode": "contact", "contact_type": "email", "contact_value": "a@example.test"}
    r = await client.post(
        "/api/v1/public/reports",
        json=report_payload(reporter=reporter),
        headers=public_headers(tenant),
    )
    assert r.status_code == 422
    assert r.json()["code"] == "VALIDATION_ERROR"
    assert set(r.json()) == {"code", "message", "request_id", "field_errors"}


async def test_emergency_redirects_to_911(client: AsyncClient, tenant: SeededTenant) -> None:
    r = await client.post(
        "/api/v1/public/reports",
        json=report_payload(immediate_danger=True),
        headers=public_headers(tenant),
    )
    assert r.status_code == 422
    assert r.json()["code"] == "EMERGENCY_CALL_911"
    assert "911" in r.json()["message"]


async def test_notice_acknowledgement_required(client: AsyncClient, tenant: SeededTenant) -> None:
    r = await client.post(
        "/api/v1/public/reports",
        json=report_payload(acknowledged=False),
        headers=public_headers(tenant),
    )
    assert r.status_code == 422
    assert r.json()["code"] == "NOTICE_NOT_ACKNOWLEDGED"


async def test_location_unknown_allowed(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant, location={"method": "unknown"})
    report = await _report(created["reference"])
    assert report.location is None and report.location_method == "unknown"


async def test_idempotency_key_replay_and_conflict(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    headers = public_headers(tenant, **{"Idempotency-Key": "test-idempotency-0001"})
    first = await client.post("/api/v1/public/reports", json=report_payload(), headers=headers)
    second = await client.post("/api/v1/public/reports", json=report_payload(), headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    changed = report_payload(description="A different description of a curbside concern.")
    third = await client.post("/api/v1/public/reports", json=changed, headers=headers)
    assert third.status_code == 409
    assert third.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


async def test_evidence_upload_strips_metadata(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant, submit=False)
    headers = public_headers(tenant, **{"X-Upload-Token": created["upload_token"]})
    original = jpeg_bytes(exif=True)
    assert Image.open(io.BytesIO(original)).getexif()
    r = await client.post(
        f"/api/v1/public/reports/{created['reference']}/evidence",
        files={"file": ("photo.jpg", original, "image/jpeg")},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    async with get_sessionmaker()() as session:
        asset = await session.scalar(
            select(EvidenceAsset).where(EvidenceAsset.id == uuid.UUID(r.json()["id"]))
        )
    assert asset is not None and asset.exif_stripped
    for key in (asset.derivative_key, asset.preview_key):
        stored = await storage.get_object(key)
        assert not dict(Image.open(io.BytesIO(stored)).getexif())
    assert asset.original_key.startswith("restricted/")


async def test_spoofed_mime_rejected(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant, submit=False)
    headers = public_headers(tenant, **{"X-Upload-Token": created["upload_token"]})
    url = f"/api/v1/public/reports/{created['reference']}/evidence"
    html = b"<html><script>alert(1)</script></html>"
    r = await client.post(url, files={"file": ("x.jpg", html, "image/jpeg")}, headers=headers)
    assert r.status_code in (415, 422)
    png_as_jpeg = io.BytesIO()
    Image.new("RGB", (64, 64)).save(png_as_jpeg, "PNG")
    r = await client.post(
        url, files={"file": ("x.jpg", png_as_jpeg.getvalue(), "image/jpeg")}, headers=headers
    )
    assert r.status_code in (415, 422)
    r = await client.post(
        url, files={"file": ("x.svg", b"<svg/>", "image/svg+xml")}, headers=headers
    )
    assert r.status_code in (415, 422)


async def test_oversized_upload_rejected(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant, submit=False)
    headers = public_headers(tenant, **{"X-Upload-Token": created["upload_token"]})
    big = jpeg_bytes() + b"\0" * (get_settings().max_upload_bytes + 10)
    r = await client.post(
        f"/api/v1/public/reports/{created['reference']}/evidence",
        files={"file": ("big.jpg", big, "image/jpeg")},
        headers=headers,
    )
    assert r.status_code == 413
    assert r.json()["code"] == "FILE_TOO_LARGE"


async def test_upload_requires_valid_token(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant, submit=False)
    r = await client.post(
        f"/api/v1/public/reports/{created['reference']}/evidence",
        files={"file": ("photo.jpg", jpeg_bytes(), "image/jpeg")},
        headers=public_headers(tenant, **{"X-Upload-Token": "wrong"}),
    )
    assert r.status_code == 403


async def test_evidence_limit(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant, submit=False)
    headers = public_headers(tenant, **{"X-Upload-Token": created["upload_token"]})
    url = f"/api/v1/public/reports/{created['reference']}/evidence"
    for i in range(5):
        r = await client.post(
            url,
            files={"file": ("p.jpg", jpeg_bytes(color=(i * 40, 0, 0)), "image/jpeg")},
            headers=headers,
        )
        assert r.status_code == 201
    r = await client.post(
        url, files={"file": ("p.jpg", jpeg_bytes(), "image/jpeg")}, headers=headers
    )
    assert r.status_code == 409


async def test_submit_runs_ai_without_disposition(
    client: AsyncClient, tenant: SeededTenant
) -> None:
    created = await create_report(client, tenant, image=True)
    report = await _report(created["reference"])
    assert report.status == "awaiting_review"
    async with get_sessionmaker()() as session:
        analysis = await session.scalar(select(AIAnalysis).where(AIAnalysis.report_id == report.id))
    assert analysis is not None
    doc = analysis.output_json
    for field in ("model_provider", "model_version", "prompt_version", "created_at"):
        assert doc[field]
    assert 0 <= doc["classification"]["confidence"] <= 1
    assert doc["classification"]["rationale"]
    assert doc["human_review_required"] is True
    assert all(p["text"].startswith("SYN") for p in doc["plate_candidates"])
    assert "evidence_quality" in doc and "duplicate_candidates" in doc


async def test_receipt_requires_token(client: AsyncClient, tenant: SeededTenant) -> None:
    created = await create_report(client, tenant)
    url = f"/api/v1/public/reports/{created['reference']}/receipt"
    ok = await client.get(
        url, headers=public_headers(tenant, **{"X-Receipt-Token": created["receipt_token"]})
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "received_awaiting_review"
    assert "description" not in ok.json()
    bad = await client.get(url, headers=public_headers(tenant, **{"X-Receipt-Token": "nope"}))
    assert bad.status_code == 404
    missing = await client.get(
        "/api/v1/public/reports/RW-XXXX-XXXX-XXXX/receipt",
        headers=public_headers(tenant, **{"X-Receipt-Token": "nope"}),
    )
    assert missing.status_code == 404


async def test_public_rate_limit(
    client: AsyncClient, tenant: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "public_report_limit_per_hour", 2)
    for _ in range(2):
        r = await client.post(
            "/api/v1/public/reports", json=report_payload(), headers=public_headers(tenant)
        )
        assert r.status_code == 201
    r = await client.post(
        "/api/v1/public/reports", json=report_payload(), headers=public_headers(tenant)
    )
    assert r.status_code == 429
    assert r.json()["code"] == "RATE_LIMITED"


async def test_xss_payload_stored_as_inert_text(client: AsyncClient, tenant: SeededTenant) -> None:
    payload = "<script>alert('x')</script> car blocking the ramp entrance"
    created = await create_report(client, tenant, description=payload)
    report = await _report(created["reference"])
    assert report.description == payload


async def test_sql_injection_in_fields_is_inert(client: AsyncClient, tenant: SeededTenant) -> None:
    payload = "'; DROP TABLE reports; -- vehicle parked on the sidewalk"
    created = await create_report(client, tenant, description=payload)
    report = await _report(created["reference"])
    assert report.description == payload
    r = await client.post(
        "/api/v1/public/reports",
        json=report_payload(category_key="x' OR '1'='1"),
        headers=public_headers(tenant),
    )
    assert r.status_code == 422
