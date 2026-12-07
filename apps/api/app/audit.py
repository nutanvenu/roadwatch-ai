import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditEvent
from .redaction import redact

GENESIS = "0" * 64


@dataclass(frozen=True)
class AuditActor:
    tenant_id: uuid.UUID
    user_id: uuid.UUID | None = None
    roles: list[str] = field(default_factory=list)
    request_id: str | None = None


def _event_digest(prev_hash: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


def _payload(event: AuditEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "tenant_id": str(event.tenant_id),
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "actor_roles": event.actor_roles,
        "action": event.action,
        "resource_type": event.resource_type,
        "resource_id": event.resource_id,
        "request_id": event.request_id,
        "metadata": event.metadata_json,
        "occurred_at": event.occurred_at.astimezone(UTC).isoformat(),
    }


async def record(
    session: AsyncSession,
    actor: AuditActor,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append a hash-chained, redacted audit event inside the caller's transaction."""
    # Flush first so row locks are always taken before the tenant audit lock (deadlock-safe order).
    await session.flush()
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"audit:{actor.tenant_id}"},
    )
    prev = await session.scalar(
        select(AuditEvent.hash)
        .where(AuditEvent.tenant_id == actor.tenant_id)
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    )
    event = AuditEvent(
        id=uuid.uuid4(),
        tenant_id=actor.tenant_id,
        actor_id=actor.user_id,
        actor_roles=sorted(actor.roles),
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        request_id=actor.request_id,
        metadata_json=redact(metadata or {}),
        occurred_at=datetime.now(UTC).replace(microsecond=0),
        prev_hash=prev or GENESIS,
    )
    event.hash = _event_digest(event.prev_hash, _payload(event))
    session.add(event)
    await session.flush()
    return event


async def verify_chain(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
    events = (
        await session.scalars(
            select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.seq)
        )
    ).all()
    prev = GENESIS
    for index, event in enumerate(events):
        if event.prev_hash != prev or _event_digest(prev, _payload(event)) != event.hash:
            return {"valid": False, "checked": index, "broken_at": str(event.id)}
        prev = event.hash
    return {"valid": True, "checked": len(events), "broken_at": None}


def serialize(event: AuditEvent) -> dict[str, Any]:
    return _payload(event) | {"prev_hash": event.prev_hash, "hash": event.hash}
