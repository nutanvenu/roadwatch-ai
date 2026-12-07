import pytest

from app.analytics import rate, suppress, suppress_total, threshold_for
from app.config import Settings
from app.errors import ApiError
from app.evidence import sniff_mime
from app.notifications import ensure_transition as notification_transition
from app.notifications import validate_template
from app.redaction import redact
from app.status import ACTIONS, TRANSITIONS, ReportStatus, can_transition, ensure_transition


def test_every_prd_status_exists() -> None:
    expected = {
        "received",
        "screening",
        "awaiting_review",
        "in_review",
        "needs_information",
        "accepted_for_routing",
        "assigned",
        "resolved",
        "duplicate",
        "insufficient_evidence",
        "out_of_scope",
        "closed",
    }
    assert {s.value for s in ReportStatus} == expected
    assert set(TRANSITIONS) == set(ReportStatus)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("received", "screening"),
        ("screening", "awaiting_review"),
        ("awaiting_review", "in_review"),
        ("in_review", "accepted_for_routing"),
        ("accepted_for_routing", "assigned"),
        ("assigned", "resolved"),
        ("resolved", "closed"),
        ("in_review", "duplicate"),
    ],
)
def test_legal_transitions(current: str, target: str) -> None:
    assert can_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("received", "assigned"),
        ("screening", "resolved"),
        ("closed", "in_review"),
        ("duplicate", "assigned"),
        ("awaiting_review", "assigned"),
        ("resolved", "in_review"),
    ],
)
def test_illegal_transitions_rejected(current: str, target: str) -> None:
    assert not can_transition(current, target)
    with pytest.raises(ApiError) as exc:
        ensure_transition(current, target)
    assert exc.value.http_status == 409


def test_negative_dispositions_require_reason() -> None:
    for action in ("insufficient_evidence", "out_of_scope", "request_information", "close"):
        assert ACTIONS[action][1] is True
    assert ACTIONS["claim"][1] is False


def test_small_cell_suppression_and_complementary() -> None:
    cells = [
        {"key": "a", "label": "A", "count": 12},
        {"key": "b", "label": "B", "count": 3},
        {"key": "c", "label": "C", "count": 7},
        {"key": "d", "label": "D", "count": 0},
    ]
    out = {c["key"]: c for c in suppress(cells, 5)}
    assert out["b"]["count"] is None and out["b"]["suppressed"]
    # Single suppressed cell would be recoverable from the total: next-smallest hidden too.
    assert out["c"]["count"] is None and out["c"]["suppressed_reason"] == "complementary"
    assert out["a"]["count"] == 12
    assert out["d"]["count"] == 0 and not out["d"]["suppressed"]


def test_threshold_never_below_five() -> None:
    assert threshold_for({"min_cell_size": 2}) == 5
    assert threshold_for({"min_cell_size": 10}) == 10
    assert suppress_total(4, 5) is None
    assert suppress_total(5, 5) == 5
    assert rate(2, 40, 5) is None
    assert rate(10, 40, 5) == 0.25


def test_redaction_of_plates_contacts_and_signed_urls() -> None:
    data = {
        "plate_text": "SYN123",
        "nested": {"contact_value": "person@example.test", "plate_candidates": [{"text": "X"}]},
        "note": "reach me at someone@example.test or +1 416 555 0199",
        "link": "http://minio/x.jpg?X-Amz-Signature=abc&X-Amz-Credential=def",
        "report_id": "c16b0989-1153-41b2-8093-277e028c155c",
        "occurred": "2026-01-01T10:00:00+00:00",
    }
    out = redact(data)
    flat = str(out)
    for secret in (
        "SYN123",
        "person@example.test",
        "someone@example.test",
        "555 0199",
        "X-Amz-Signature",
    ):
        assert secret not in flat
    assert out["report_id"] == data["report_id"]
    assert out["occurred"] == data["occurred"]


def test_mime_sniffing() -> None:
    assert sniff_mime(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert sniff_mime(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert sniff_mime(b"<script>alert(1)</script>") is None


def test_real_notifications_flag_cannot_be_enabled() -> None:
    with pytest.raises(ValueError):
        Settings(feature_real_notifications=True)


def test_production_requires_real_secrets() -> None:
    with pytest.raises(ValueError):
        Settings(environment="production")


def test_notification_state_machine() -> None:
    notification_transition("draft", "pending_supervisor_approval")
    notification_transition("approved-sandbox", "sent-simulated")
    for current, target in [
        ("draft", "sent-simulated"),
        ("sent-simulated", "draft"),
        ("cancelled", "approved-sandbox"),
    ]:
        with pytest.raises(ApiError):
            notification_transition(current, target)


def test_templates_cannot_reference_plates_or_owners() -> None:
    for body in ("Hello {plate_text}", "Dear {owner_name}", "{vehicle_make} parked", "{x}"):
        with pytest.raises(ApiError):
            validate_template(body)
    validate_template("{municipality_name}: concern in '{category_label}' {general_area}.")
