from enum import StrEnum


class Role(StrEnum):
    INTAKE_REVIEWER = "intake_reviewer"
    MUNICIPAL_SUPERVISOR = "municipal_supervisor"
    ANALYTICS_VIEWER = "analytics_viewer"
    PLATFORM_ADMINISTRATOR = "platform_administrator"
    AUDITOR = "auditor"
    # Scope roles: granted separately from dashboard roles (PRD 3.1).
    SENSITIVE_EVIDENCE_VIEWER = "sensitive_evidence_viewer"
    CONTACT_VIEWER = "contact_viewer"


class Perm(StrEnum):
    REPORTS_READ = "reports:read"
    REPORTS_CORRECT = "reports:correct"
    REPORTS_ACT = "reports:act"
    REPORTS_ASSIGN = "reports:assign"
    AI_RUN = "ai:run"
    NOTIFICATIONS_DRAFT = "notifications:draft"
    NOTIFICATIONS_APPROVE = "notifications:approve"
    ANALYTICS_READ = "analytics:read"
    ANALYTICS_EXPORT = "analytics:export"
    ADMIN_MANAGE = "admin:manage"
    AUDIT_READ = "audit:read"
    AUDIT_EXPORT = "audit:export"
    SENSITIVE_EVIDENCE = "sensitive:evidence"
    SENSITIVE_CONTACT = "sensitive:contact"


ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.INTAKE_REVIEWER: frozenset(
        {
            Perm.REPORTS_READ,
            Perm.REPORTS_CORRECT,
            Perm.REPORTS_ACT,
            Perm.AI_RUN,
            Perm.NOTIFICATIONS_DRAFT,
        }
    ),
    Role.MUNICIPAL_SUPERVISOR: frozenset(
        {
            Perm.REPORTS_READ,
            Perm.REPORTS_CORRECT,
            Perm.REPORTS_ACT,
            Perm.REPORTS_ASSIGN,
            Perm.AI_RUN,
            Perm.NOTIFICATIONS_DRAFT,
            Perm.NOTIFICATIONS_APPROVE,
            Perm.ANALYTICS_READ,
        }
    ),
    Role.ANALYTICS_VIEWER: frozenset({Perm.ANALYTICS_READ, Perm.ANALYTICS_EXPORT}),
    Role.PLATFORM_ADMINISTRATOR: frozenset({Perm.ADMIN_MANAGE, Perm.AUDIT_READ}),
    Role.AUDITOR: frozenset({Perm.AUDIT_READ, Perm.AUDIT_EXPORT, Perm.REPORTS_READ}),
    Role.SENSITIVE_EVIDENCE_VIEWER: frozenset({Perm.SENSITIVE_EVIDENCE}),
    Role.CONTACT_VIEWER: frozenset({Perm.SENSITIVE_CONTACT}),
}

SCOPE_ROLES = frozenset({Role.SENSITIVE_EVIDENCE_VIEWER, Role.CONTACT_VIEWER})


def permissions_for(roles: list[str]) -> frozenset[Perm]:
    granted: set[Perm] = set()
    for role in roles:
        try:
            granted |= ROLE_PERMISSIONS[Role(role)]
        except ValueError:
            continue
    return frozenset(granted)
