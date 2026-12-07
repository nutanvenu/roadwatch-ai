import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from ..audit import AuditActor, record
from ..config import get_settings
from ..db import get_session
from ..deps import Principal, client_key, current_principal, request_id, roles_for
from ..errors import ApiError, unauthenticated
from ..models import Tenant, User, UserSession
from ..rate_limit import limiter
from ..rbac import permissions_for
from ..security import (
    anonymised_client_key,
    create_access_token,
    new_secret_token,
    token_digest,
    verify_password,
)
from .schemas import LoginIn

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
REFRESH_COOKIE = "rw_refresh"
_INVALID = "Email or password is incorrect"


def _profile(user: User, tenant: Tenant, roles: list[str]) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "tenant": {"id": str(tenant.id), "slug": tenant.slug, "name": tenant.name},
        "roles": roles,
        "permissions": sorted(permissions_for(roles)),
    }


async def _issue(
    session: AsyncSession, response: Response, user: User, tenant: Tenant
) -> dict[str, Any]:
    settings = get_settings()
    refresh = new_secret_token()
    staff_session = UserSession(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        user_id=user.id,
        refresh_hash=token_digest(refresh),
        expires_at=datetime.now(UTC) + timedelta(hours=settings.refresh_token_hours),
    )
    session.add(staff_session)
    await session.flush()
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=settings.refresh_token_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api/v1/auth",
    )
    roles = await roles_for(session, user)
    return {
        "access_token": create_access_token(user.id, tenant.id, staff_session.id),
        "token_type": "bearer",
        "expires_in": settings.access_token_minutes * 60,
        "user": _profile(user, tenant, roles),
    }


@router.post("/login")
async def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    settings = get_settings()
    email = payload.email.strip().lower()
    limiter.check(
        f"login:{anonymised_client_key(client_key(request))}:{token_digest(email)[:12]}",
        settings.login_limit_per_15_minutes,
        900,
    )
    tenant = await session.scalar(
        select(Tenant).where(Tenant.slug == (payload.tenant or settings.tenant_id_default))
    )
    if tenant is None:
        raise unauthenticated(_INVALID)
    user = await session.scalar(
        select(User).where(User.tenant_id == tenant.id, func.lower(User.email) == email)
    )
    now = datetime.now(UTC)
    actor = AuditActor(tenant_id=tenant.id, request_id=request_id(request))
    if user is None or user.status != "active":
        await record(session, actor, "auth.login_failed", "user", None, {"reason": "unknown"})
        await session.commit()
        raise unauthenticated(_INVALID)
    if user.locked_until and user.locked_until > now:
        raise ApiError(
            status.HTTP_423_LOCKED,
            "ACCOUNT_LOCKED",
            "Too many failed attempts. Try again later or contact an administrator.",
        )
    if not verify_password(user.password_hash, payload.password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
        await record(
            session,
            AuditActor(tenant_id=tenant.id, user_id=user.id, request_id=request_id(request)),
            "auth.login_failed",
            "user",
            user.id,
            {"reason": "bad_password"},
        )
        await session.commit()
        raise unauthenticated(_INVALID)
    user.failed_login_count = 0
    user.locked_until = None
    body = await _issue(session, response, user, tenant)
    await record(
        session,
        AuditActor(
            tenant_id=tenant.id,
            user_id=user.id,
            roles=body["user"]["roles"],
            request_id=request_id(request),
        ),
        "auth.login_succeeded",
        "user",
        user.id,
    )
    await session.commit()
    return body


@router.post("/refresh")
async def refresh(
    request: Request,
    response: Response,
    rw_refresh: str | None = Cookie(default=None),
    x_roadwatch_csrf: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if x_roadwatch_csrf != "1":
        raise ApiError(status.HTTP_403_FORBIDDEN, "CSRF_REQUIRED", "Missing CSRF header")
    if not rw_refresh:
        raise unauthenticated()
    now = datetime.now(UTC)
    # Atomic compare-and-revoke so concurrent refreshes cannot both rotate the same session.
    rotated = (
        await session.execute(
            update(UserSession)
            .where(
                UserSession.refresh_hash == token_digest(rw_refresh),
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
            )
            .values(revoked_at=now)
            .returning(UserSession.user_id, UserSession.tenant_id)
        )
    ).one_or_none()
    if rotated is None:
        raise unauthenticated("Your session has expired; please sign in again")
    user = await session.get(User, rotated.user_id)
    tenant = await session.get(Tenant, rotated.tenant_id)
    if user is None or tenant is None or user.status != "active":
        raise unauthenticated()
    body = await _issue(session, response, user, tenant)
    await session.commit()
    return body


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    principal: Principal = Depends(current_principal),
    rw_refresh: str | None = Cookie(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    now = datetime.now(UTC)
    sessions = (
        await session.scalars(
            select(UserSession).where(
                UserSession.user_id == principal.user.id, UserSession.revoked_at.is_(None)
            )
        )
    ).all()
    for item in sessions:
        if rw_refresh is None or item.refresh_hash == token_digest(rw_refresh):
            item.revoked_at = now
    await record(session, principal.actor, "auth.logout", "user", principal.user.id)
    await session.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me")
async def me(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    return _profile(principal.user, principal.tenant, principal.roles)
