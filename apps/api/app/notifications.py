"""Notification sandbox. There is no real delivery provider in this codebase."""

import os
import re
from enum import StrEnum

from starlette import status

from .config import get_settings
from .errors import ApiError


class NotificationStatus(StrEnum):
    DISABLED = "disabled"
    DRAFT = "draft"
    PENDING_SUPERVISOR_APPROVAL = "pending_supervisor_approval"
    APPROVED_SANDBOX = "approved-sandbox"
    SENT_SIMULATED = "sent-simulated"
    CANCELLED = "cancelled"


N = NotificationStatus
TRANSITIONS: dict[str, frozenset[str]] = {
    N.DISABLED: frozenset({N.DRAFT, N.CANCELLED}),
    N.DRAFT: frozenset({N.PENDING_SUPERVISOR_APPROVAL, N.CANCELLED}),
    N.PENDING_SUPERVISOR_APPROVAL: frozenset({N.APPROVED_SANDBOX, N.CANCELLED}),
    N.APPROVED_SANDBOX: frozenset({N.SENT_SIMULATED, N.CANCELLED}),
    N.SENT_SIMULATED: frozenset(),
    N.CANCELLED: frozenset(),
}

FORBIDDEN_PLACEHOLDERS = re.compile(r"\{[^}]*(plate|owner|vehicle|name|address)[^}]*\}", re.I)
ALLOWED_PLACEHOLDERS = {"municipality_name", "category_label", "general_area"}
_TRUE = {"1", "true", "yes", "on"}


def ensure_transition(current: str, target: str) -> None:
    if target not in TRANSITIONS.get(current, frozenset()):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "INVALID_NOTIFICATION_TRANSITION",
            f"A notification in status '{current}' cannot move to '{target}'",
        )


def real_notifications_requested() -> bool:
    """True if anything asks for real delivery, read fresh from the environment every call."""
    return get_settings().feature_real_notifications or (
        os.environ.get("FEATURE_REAL_NOTIFICATIONS", "").strip().lower() in _TRUE
    )


def reject_real_send() -> ApiError:
    """Real delivery is never available; callers always raise this error."""
    reason = (
        "FEATURE_REAL_NOTIFICATIONS was set, but this prototype has no real delivery provider"
        if real_notifications_requested()
        else "Real notifications are disabled (FEATURE_REAL_NOTIFICATIONS=false)"
    )
    return ApiError(
        status.HTTP_403_FORBIDDEN,
        "REAL_NOTIFICATIONS_DISABLED",
        f"{reason}. Only simulated sandbox sends are possible.",
    )


def _without_allowed(body: str) -> str:
    return re.sub(r"\{(" + "|".join(sorted(ALLOWED_PLACEHOLDERS)) + r")\}", "", body)


def validate_template(body: str) -> None:
    if FORBIDDEN_PLACEHOLDERS.search(_without_allowed(body)):
        raise ApiError(
            422,
            "TEMPLATE_NOT_ALLOWED",
            "Templates cannot reference plates, vehicles, owners, names or addresses",
        )
    for placeholder in re.findall(r"\{([^}]*)\}", body):
        if placeholder not in ALLOWED_PLACEHOLDERS:
            raise ApiError(422, "TEMPLATE_NOT_ALLOWED", f"Unknown placeholder '{placeholder}'")


def render(body: str, municipality_name: str, category_label: str, general_area: str) -> str:
    validate_template(body)
    return body.format(
        municipality_name=municipality_name,
        category_label=category_label,
        general_area=general_area,
    )
