import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import jwt
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from .audit import AuditActor
from .config import get_settings
from .db import get_session
from .errors import ApiError, forbidden, unauthenticated
from .models import RoleAssignment, Tenant, User, UserSession
from .rbac import Perm, permissions_for
from .security import decode_access_token


@dataclass(frozen=True)
class Principal:
    user: User
    tenant: Tenant
    roles: list[str]
    permissions: frozenset[Perm]
    request_id: str | None

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.tenant.id

    def has(self, perm: Perm) -> bool:
        return perm in self.permissions

    def require(self, perm: Perm) -> None:
        if perm not in self.permissions:
            raise forbidden()

    @property
    def actor(self) -> AuditActor:
        return AuditActor(
            tenant_id=self.tenant.id,
            user_id=self.user.id,
            roles=self.roles,
            request_id=self.request_id,
        )


def request_id(request: Request) -> str | None:
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


async def roles_for(session: AsyncSession, user: User) -> list[str]:
    return sorted(
        (
            await session.scalars(
                select(RoleAssignment.role).where(
                    RoleAssignment.user_id == user.id, RoleAssignment.tenant_id == user.tenant_id
                )
            )
        ).all()
    )


async def current_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthenticated()
    try:
        claims = decode_access_token(authorization.split(" ", 1)[1].strip())
        user_id = uuid.UUID(claims["sub"])
        tenant_id = uuid.UUID(claims["tid"])
        session_id = uuid.UUID(claims["sid"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise unauthenticated("Your session is invalid or has expired") from exc
    user = await session.get(User, user_id)
    tenant = await session.get(Tenant, tenant_id)
    staff_session = await session.get(UserSession, session_id)
    if (
        user is None
        or tenant is None
        or user.tenant_id != tenant.id
        or user.status != "active"
        or staff_session is None
        or staff_session.user_id != user.id
        or staff_session.revoked_at is not None
        or staff_session.expires_at <= datetime.now(UTC)
    ):
        raise unauthenticated("Your session is invalid or has expired")
    roles = await roles_for(session, user)
    return Principal(user, tenant, roles, permissions_for(roles), request_id(request))


def require(*perms: Perm) -> Callable[..., Coroutine[Any, Any, Principal]]:
    async def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        for perm in perms:
            principal.require(perm)
        return principal

    return dependency


async def public_tenant(
    session: AsyncSession = Depends(get_session),
    x_roadwatch_tenant: str | None = Header(default=None),
) -> Tenant:
    slug = x_roadwatch_tenant or get_settings().tenant_id_default
    tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "TENANT_NOT_FOUND", "Service area not found")
    return tenant


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"
