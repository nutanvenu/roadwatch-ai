import csv
import io
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from ..audit import record, serialize, verify_chain
from ..db import get_session
from ..deps import Principal, require
from ..errors import ApiError, forbidden, not_found
from ..models import AuditEvent, Category, NotificationTemplate, RoleAssignment, Team, User
from ..notifications import validate_template
from ..rbac import Perm, Role
from ..redaction import csv_safe
from ..security import hash_password
from .schemas import Strict, clean_text

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class UserCreate(Strict):
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=256)
    roles: list[Role] = Field(default_factory=list)


class RolesUpdate(Strict):
    roles: list[Role]


class UserStatusUpdate(Strict):
    status: str = Field(pattern="^(active|disabled)$")


class CategoryUpsert(Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    label: str = Field(min_length=2, max_length=120)
    examples: str = Field(default="", max_length=1000)
    municipal_use: str = Field(default="", max_length=1000)
    severity_guidance: str = Field(default="", max_length=1000)
    keywords: list[str] = Field(default_factory=list, max_length=50)
    active: bool = True
    sort_order: int = Field(default=100, ge=0, le=10000)


class TeamUpsert(Strict):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    active: bool = True


class TemplateUpsert(Strict):
    name: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=20, max_length=1000)
    approved: bool = False


class TenantConfigUpdate(Strict):
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    min_cell_size: int | None = Field(default=None, ge=5, le=100)
    map_grid_degrees: float | None = Field(default=None, ge=0.005, le=0.1)
    ai_priority_threshold: float | None = Field(default=None, ge=0, le=1)
    notifications_enabled: bool | None = None
    require_accept_reason: bool | None = None


def _id(value: str, resource: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise not_found(resource) from exc


async def _user_out(session: AsyncSession, user: User) -> dict[str, Any]:
    roles = (
        await session.scalars(select(RoleAssignment.role).where(RoleAssignment.user_id == user.id))
    ).all()
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "status": user.status,
        "roles": sorted(roles),
        "created_at": user.created_at,
    }


@router.get("/users")
async def list_users(
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    users = (
        await session.scalars(
            select(User).where(User.tenant_id == principal.tenant_id).order_by(User.email)
        )
    ).all()
    return [await _user_out(session, u) for u in users]


@router.post("/users", status_code=201)
async def create_user(
    payload: UserCreate,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    email = payload.email.lower()
    exists = await session.scalar(
        select(User).where(User.tenant_id == principal.tenant_id, User.email == email)
    )
    if exists:
        raise ApiError(409, "USER_EXISTS", "A user with this email already exists")
    user = User(
        tenant_id=principal.tenant_id,
        email=email,
        display_name=clean_text(payload.display_name),
        password_hash=hash_password(payload.password),
    )
    session.add(user)
    await session.flush()
    for role in set(payload.roles):
        session.add(
            RoleAssignment(
                tenant_id=principal.tenant_id,
                user_id=user.id,
                role=role,
                granted_by=principal.user.id,
            )
        )
    await record(
        session,
        principal.actor,
        "admin.user_created",
        "user",
        user.id,
        {"roles": sorted(set(payload.roles))},
    )
    await session.commit()
    return await _user_out(session, user)


@router.put("/users/{user_id}/roles")
async def set_roles(
    user_id: str,
    payload: RolesUpdate,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    user = await session.scalar(
        select(User).where(User.id == _id(user_id, "User"), User.tenant_id == principal.tenant_id)
    )
    if user is None:
        raise not_found("User")
    if user.id == principal.user.id:
        raise forbidden("Administrators cannot change their own roles")
    roles = sorted(set(payload.roles))
    await session.execute(delete(RoleAssignment).where(RoleAssignment.user_id == user.id))
    for role in roles:
        session.add(
            RoleAssignment(
                tenant_id=principal.tenant_id,
                user_id=user.id,
                role=role,
                granted_by=principal.user.id,
            )
        )
    await record(session, principal.actor, "admin.roles_changed", "user", user.id, {"roles": roles})
    await session.commit()
    return await _user_out(session, user)


@router.patch("/users/{user_id}")
async def set_user_status(
    user_id: str,
    payload: UserStatusUpdate,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    user = await session.scalar(
        select(User).where(User.id == _id(user_id, "User"), User.tenant_id == principal.tenant_id)
    )
    if user is None:
        raise not_found("User")
    if user.id == principal.user.id:
        raise forbidden("Administrators cannot disable themselves")
    user.status = payload.status
    await record(
        session,
        principal.actor,
        "admin.user_status_changed",
        "user",
        user.id,
        {"status": payload.status},
    )
    await session.commit()
    return await _user_out(session, user)


@router.get("/categories")
async def list_categories(
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(Category)
        .where(Category.tenant_id == principal.tenant_id)
        .order_by(Category.sort_order, Category.label)
    )
    return [
        {
            "id": str(c.id),
            "key": c.key,
            "label": c.label,
            "examples": c.examples,
            "active": c.active,
            "sort_order": c.sort_order,
        }
        for c in rows
    ]


@router.get("/teams")
async def list_teams(
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(Team).where(Team.tenant_id == principal.tenant_id).order_by(Team.name)
    )
    return [
        {"id": str(t.id), "name": t.name, "description": t.description, "active": t.active}
        for t in rows
    ]


@router.get("/notification-templates")
async def list_templates(
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(NotificationTemplate)
        .where(NotificationTemplate.tenant_id == principal.tenant_id)
        .order_by(NotificationTemplate.name)
    )
    return [{"id": str(t.id), "name": t.name, "body": t.body, "approved": t.approved} for t in rows]


@router.post("/categories", status_code=201)
async def upsert_category(
    payload: CategoryUpsert,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    category = await session.scalar(
        select(Category).where(
            Category.tenant_id == principal.tenant_id, Category.key == payload.key
        )
    )
    created = category is None
    if category is None:
        category = Category(tenant_id=principal.tenant_id, key=payload.key)
        session.add(category)
    for field, value in payload.model_dump(exclude={"key"}, exclude_unset=not created).items():
        setattr(category, field, clean_text(value) if isinstance(value, str) else value)
    await session.flush()
    await record(
        session,
        principal.actor,
        "admin.category_created" if created else "admin.category_updated",
        "category",
        category.id,
        {"key": category.key, "active": category.active},
    )
    await session.commit()
    return {
        "id": str(category.id),
        "key": category.key,
        "label": category.label,
        "active": category.active,
    }


@router.post("/teams", status_code=201)
async def create_team(
    payload: TeamUpsert,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    team = Team(
        tenant_id=principal.tenant_id,
        name=clean_text(payload.name),
        description=clean_text(payload.description),
        active=payload.active,
    )
    session.add(team)
    await session.flush()
    await record(session, principal.actor, "admin.team_created", "team", team.id)
    await session.commit()
    return {"id": str(team.id), "name": team.name, "active": team.active}


@router.post("/notification-templates", status_code=201)
async def create_template(
    payload: TemplateUpsert,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    validate_template(payload.body)
    template = NotificationTemplate(
        tenant_id=principal.tenant_id,
        key=f"custom_{uuid.uuid4().hex[:8]}",
        name=payload.name,
        body=payload.body,
        approved=payload.approved,
    )
    session.add(template)
    await session.flush()
    await record(
        session,
        principal.actor,
        "admin.template_created",
        "notification_template",
        template.id,
        {"approved": payload.approved},
    )
    await session.commit()
    return {"id": str(template.id), "name": template.name, "approved": template.approved}


@router.get("/tenant")
async def get_tenant(principal: Principal = Depends(require(Perm.ADMIN_MANAGE))) -> dict[str, Any]:
    t = principal.tenant
    return {
        "id": str(t.id),
        "slug": t.slug,
        "name": t.name,
        "jurisdiction": t.jurisdiction,
        "timezone": t.timezone,
        "config": t.config_json,
    }


@router.patch("/tenant")
async def update_tenant(
    payload: TenantConfigUpdate,
    principal: Principal = Depends(require(Perm.ADMIN_MANAGE)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_none=True)
    tenant = principal.tenant
    tenant.config_json = {**tenant.config_json, **changes}
    session.add(tenant)
    await record(
        session,
        principal.actor,
        "admin.tenant_config_changed",
        "tenant",
        tenant.id,
        {"fields": sorted(changes)},
    )
    await session.commit()
    return {"id": str(tenant.id), "config": tenant.config_json}


def _audit_query(
    principal: Principal,
    action: str | None,
    resource_id: str | None,
    actor_id: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> Any:
    query = select(AuditEvent).where(AuditEvent.tenant_id == principal.tenant_id)
    if action:
        query = query.where(AuditEvent.action.startswith(action))
    if resource_id:
        query = query.where(AuditEvent.resource_id == resource_id)
    if actor_id:
        query = query.where(AuditEvent.actor_id == _id(actor_id, "User"))
    if date_from:
        query = query.where(AuditEvent.occurred_at >= date_from)
    if date_to:
        query = query.where(AuditEvent.occurred_at < date_to)
    return query


@router.get("/audit-events")
async def audit_events(
    principal: Principal = Depends(require(Perm.AUDIT_READ)),
    session: AsyncSession = Depends(get_session),
    action: str | None = Query(default=None, max_length=80),
    resource_id: str | None = Query(default=None, max_length=64),
    actor_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    cursor: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    query = _audit_query(principal, action, resource_id, actor_id, date_from, date_to)
    if cursor is not None:
        query = query.where(AuditEvent.seq < cursor)
    rows = list(
        (await session.scalars(query.order_by(AuditEvent.seq.desc()).limit(limit + 1))).all()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [serialize(e) for e in rows],
        "next_cursor": str(rows[-1].seq) if has_more and rows else None,
        "limit": limit,
    }


@router.get("/audit-events/verify")
async def audit_verify(
    principal: Principal = Depends(require(Perm.AUDIT_READ)),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await verify_chain(session, principal.tenant_id)


@router.get("/audit-events/export.csv")
async def audit_export(
    principal: Principal = Depends(require(Perm.AUDIT_EXPORT)),
    session: AsyncSession = Depends(get_session),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Response:
    rows = (
        await session.scalars(
            _audit_query(principal, None, None, None, date_from, date_to).order_by(AuditEvent.seq)
        )
    ).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "occurred_at",
            "action",
            "actor_id",
            "actor_roles",
            "resource_type",
            "resource_id",
            "request_id",
            "metadata",
            "hash",
        ]
    )
    for e in rows:
        item = serialize(e)
        writer.writerow(
            [
                csv_safe(value)
                for value in (
                    item["occurred_at"],
                    item["action"],
                    item["actor_id"],
                    ";".join(item["actor_roles"]),
                    item["resource_type"],
                    item["resource_id"],
                    item["request_id"],
                    item["metadata"],
                    item["hash"],
                )
            ]
        )
    await record(session, principal.actor, "audit.exported", "audit", None, {"rows": len(rows)})
    await session.commit()
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        status_code=status.HTTP_200_OK,
        headers={"Content-Disposition": 'attachment; filename="audit-events.csv"'},
    )
