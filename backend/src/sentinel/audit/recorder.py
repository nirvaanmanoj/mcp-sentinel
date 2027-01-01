"""Writes audit events.

`record` only adds to the caller's transaction. Committing a change and its event together means
there is never one without the other.
"""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sentinel.audit.redaction import clean_text
from sentinel.auth.service import AgentIdentity
from sentinel.db.models import AuditEvent, AuditOutcome, OutcomeStatus, User
from sentinel.logging import request_id_var
from sentinel.policy.engine import Decision

logger = logging.getLogger(__name__)

MAX_RESOURCE = 1000

_ERRORS = {
    OutcomeStatus.TOOL_ERROR: "The tool reported a failure.",
    OutcomeStatus.UNKNOWN: "The tool server gave no usable answer.",
}


@dataclass(frozen=True)
class Actor:
    """Who did it, copied into the event so that later renames do not alter history."""

    name: str
    user_id: UUID | None = None
    api_key_id: UUID | None = None
    api_key_name: str | None = None

    @classmethod
    def from_user(cls, user: User) -> "Actor":
        return cls(user.email, user.id)

    @classmethod
    def from_agent(cls, agent: AgentIdentity) -> "Actor":
        return cls(agent.user_email, agent.user_id, agent.api_key_id, agent.api_key_name)


SYSTEM = Actor("system")


def record(
    db: AsyncSession,
    actor: Actor,
    action: str,
    *,
    resource: str | None = None,
    details: dict[str, Any] | None = None,
    tool: str | None = None,
    decision: Decision | None = None,
    approval_id: UUID | None = None,
) -> AuditEvent:
    event = AuditEvent(
        request_id=request_id_var.get(),
        actor=actor.name,
        actor_user_id=actor.user_id,
        api_key_id=actor.api_key_id,
        api_key_name=actor.api_key_name,
        action=action,
        resource=clean_text(resource, MAX_RESOURCE) if resource is not None else None,
        details=details or {},
        tool=clean_text(tool, 128) if tool is not None else None,
        decision=decision.effect if decision else None,
        policy=decision.policy if decision else None,
        reason=clean_text(decision.reason) if decision else None,
        approval_id=approval_id,
    )
    db.add(event)
    return event


def record_outcome(
    db: AsyncSession, event_id: int, status: OutcomeStatus, duration_ms: float
) -> None:
    """Add how an event ended. The event itself is never changed.

    The tool's own error text is left out, as it can repeat the arguments.
    """
    db.add(
        AuditOutcome(
            event_id=event_id,
            status=status,
            duration_ms=round(duration_ms),
            error=_ERRORS.get(status),
        )
    )


async def try_record_outcome(
    session_factory: async_sessionmaker[AsyncSession],
    event_id: int,
    status: OutcomeStatus,
    duration_ms: float,
) -> None:
    """Record an outcome on its own. The tool has already run, so a failure here must not hide its
    answer from the agent. The event then shows its outcome as unknown.
    """
    try:
        async with session_factory() as db:
            record_outcome(db, event_id, status, duration_ms)
            await db.commit()
    except Exception:
        logger.exception("could not record an outcome", extra={"event_id": event_id})
