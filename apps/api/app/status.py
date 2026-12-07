from enum import StrEnum

from starlette import status as http

from .errors import ApiError


class ReportStatus(StrEnum):
    RECEIVED = "received"
    SCREENING = "screening"
    AWAITING_REVIEW = "awaiting_review"
    IN_REVIEW = "in_review"
    NEEDS_INFORMATION = "needs_information"
    ACCEPTED_FOR_ROUTING = "accepted_for_routing"
    ASSIGNED = "assigned"
    RESOLVED = "resolved"
    DUPLICATE = "duplicate"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    OUT_OF_SCOPE = "out_of_scope"
    CLOSED = "closed"


S = ReportStatus
_REVIEWABLE = {S.AWAITING_REVIEW, S.IN_REVIEW, S.NEEDS_INFORMATION}
_DISPOSITIONS = {S.DUPLICATE, S.INSUFFICIENT_EVIDENCE, S.OUT_OF_SCOPE, S.CLOSED}

TRANSITIONS: dict[ReportStatus, frozenset[ReportStatus]] = {
    S.RECEIVED: frozenset({S.SCREENING, S.AWAITING_REVIEW, S.CLOSED}),
    S.SCREENING: frozenset({S.AWAITING_REVIEW}),
    S.AWAITING_REVIEW: frozenset(
        {S.IN_REVIEW, S.NEEDS_INFORMATION, S.ACCEPTED_FOR_ROUTING, S.SCREENING} | _DISPOSITIONS
    ),
    S.IN_REVIEW: frozenset(
        {S.AWAITING_REVIEW, S.NEEDS_INFORMATION, S.ACCEPTED_FOR_ROUTING, S.SCREENING}
        | _DISPOSITIONS
    ),
    S.NEEDS_INFORMATION: frozenset({S.IN_REVIEW, S.ACCEPTED_FOR_ROUTING} | _DISPOSITIONS),
    S.ACCEPTED_FOR_ROUTING: frozenset({S.ASSIGNED, S.CLOSED}),
    S.ASSIGNED: frozenset({S.ASSIGNED, S.RESOLVED, S.CLOSED}),
    S.RESOLVED: frozenset({S.CLOSED}),
    S.DUPLICATE: frozenset({S.CLOSED}),
    S.INSUFFICIENT_EVIDENCE: frozenset({S.CLOSED}),
    S.OUT_OF_SCOPE: frozenset({S.CLOSED}),
    S.CLOSED: frozenset(),
}

TERMINAL_FOR_RETENTION = frozenset(
    {S.CLOSED, S.RESOLVED, S.DUPLICATE, S.INSUFFICIENT_EVIDENCE, S.OUT_OF_SCOPE}
)
QUEUE_STATUSES = frozenset(_REVIEWABLE | {S.RECEIVED, S.SCREENING})

# Appendix B review actions: target status and whether a reason/comment is required.
ACTIONS: dict[str, tuple[ReportStatus, bool]] = {
    "claim": (S.IN_REVIEW, False),
    "release": (S.AWAITING_REVIEW, False),
    "accept_for_routing": (S.ACCEPTED_FOR_ROUTING, False),
    "request_information": (S.NEEDS_INFORMATION, True),
    "mark_duplicate": (S.DUPLICATE, False),
    "insufficient_evidence": (S.INSUFFICIENT_EVIDENCE, True),
    "out_of_scope": (S.OUT_OF_SCOPE, True),
    "resolve": (S.RESOLVED, True),
    "close": (S.CLOSED, True),
}


def can_transition(current: str, target: str) -> bool:
    try:
        return ReportStatus(target) in TRANSITIONS[ReportStatus(current)]
    except ValueError:
        return False


def ensure_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise ApiError(
            http.HTTP_409_CONFLICT,
            "INVALID_STATUS_TRANSITION",
            f"A report in status '{current}' cannot move to '{target}'",
        )


def public_status(current: str) -> str:
    """Limited status shown on the public receipt; never implies a finding."""
    if current in (S.RECEIVED, S.SCREENING, S.AWAITING_REVIEW):
        return "received_awaiting_review"
    if current in (S.CLOSED, S.RESOLVED, S.DUPLICATE, S.INSUFFICIENT_EVIDENCE, S.OUT_OF_SCOPE):
        return "review_complete"
    return "under_review"
