"""Reads the audit log."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, null, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.permissions import Permission, has_permission
from sentinel.db.models import (
    EXECUTION_LIMIT,
    ApprovalRequest,
    ApprovalStatus,
    AuditEvent,
    AuditOutcome,
    User,
)
from sentinel.policy.model import Effect

TOOL_CALL = "tool.call"
APPROVED = "approval.approved"

_was_forwarded = or_(
    AuditEvent.action == APPROVED,
    and_(AuditEvent.action == TOOL_CALL, AuditEvent.decision == Effect.ALLOW),
)
# A forwarded call without an outcome is still running, or its outcome was lost. Say so rather than
# guess. None for events that have nothing to run, such as a policy change.
execution = case(
    (AuditOutcome.status.is_not(None), AuditOutcome.status),
    (and_(_was_forwarded, AuditEvent.occurred_at < func.now() - EXECUTION_LIMIT), "unknown"),
    (_was_forwarded, "running"),
    (or_(AuditEvent.action == TOOL_CALL, AuditEvent.action.startswith("approval.")), "not_run"),
    else_=null(),
)


@dataclass(frozen=True)
class EventFilter:
    action: str | None = None
    decision: Effect | None = None
    execution: str | None = None
    actor: str | None = None
    tool: str | None = None
    approval_id: Any | None = None
    search: str | None = None
    since: datetime | None = None
    until: datetime | None = None


@dataclass(frozen=True)
class EventRow:
    event: AuditEvent
    outcome: AuditOutcome | None
    execution: str | None


def _visible_to(user: User) -> ColumnElement[bool]:
    """Administrators see everything. Others see what they and their agents did, and what was
    decided about their agents' requests.
    """
    if has_permission(user.role, Permission.VIEW_ALL_AUDIT):
        return AuditEvent.id.is_not(None)
    own_requests = select(ApprovalRequest.id).where(ApprovalRequest.user_id == user.id)
    return or_(AuditEvent.actor_user_id == user.id, AuditEvent.approval_id.in_(own_requests))


async def find_events(
    db: AsyncSession, user: User, wanted: EventFilter, limit: int, before: int | None = None
) -> list[EventRow]:
    """Newest first. Pass the last ID of a page as `before` to get the next one."""
    conditions: list[ColumnElement[bool]] = [_visible_to(user)]
    if before is not None:
        conditions.append(AuditEvent.id < before)
    for column, value in (
        (AuditEvent.action, wanted.action),
        (AuditEvent.decision, wanted.decision),
        (AuditEvent.tool, wanted.tool),
        (AuditEvent.approval_id, wanted.approval_id),
        (execution, wanted.execution),
    ):
        if value is not None:
            conditions.append(column == value)
    if wanted.actor is not None:
        conditions.append(AuditEvent.actor == wanted.actor.lower())
    if wanted.since is not None:
        conditions.append(AuditEvent.occurred_at >= wanted.since)
    if wanted.until is not None:
        conditions.append(AuditEvent.occurred_at < wanted.until)
    if wanted.search:
        searchable = (
            AuditEvent.resource,
            AuditEvent.tool,
            AuditEvent.actor,
            AuditEvent.action,
            AuditEvent.policy,
            AuditEvent.reason,
            AuditEvent.request_id,
        )
        conditions.append(
            or_(*(column.icontains(wanted.search, autoescape=True) for column in searchable))
        )
    rows = await db.execute(
        select(AuditEvent, AuditOutcome, execution)
        .outerjoin(AuditOutcome, AuditOutcome.event_id == AuditEvent.id)
        .where(*conditions)
        .order_by(AuditEvent.id.desc())
        .limit(limit)
    )
    return [EventRow(*row) for row in rows]


async def count_calls(db: AsyncSession, user: User, period: timedelta) -> dict[Effect, int]:
    """Tool calls by decision."""
    rows = await db.execute(
        select(AuditEvent.decision, func.count())
        .where(
            _visible_to(user),
            AuditEvent.action == TOOL_CALL,
            AuditEvent.occurred_at >= func.now() - period,
        )
        .group_by(AuditEvent.decision)
    )
    counts = {str(decision): count for decision, count in rows}
    return {effect: counts.get(effect, 0) for effect in Effect}


async def count_pending_approvals(db: AsyncSession, user: User) -> int:
    query = (
        select(func.count())
        .select_from(ApprovalRequest)
        .where(ApprovalRequest.effective_status == ApprovalStatus.PENDING)
    )
    if not has_permission(user.role, Permission.DECIDE_APPROVALS):
        query = query.where(ApprovalRequest.user_id == user.id)
    return await db.scalar(query) or 0
