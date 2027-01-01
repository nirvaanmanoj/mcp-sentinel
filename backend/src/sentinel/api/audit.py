"""Reading the audit log. There is no endpoint, for anyone, that changes it."""

import uuid
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from sentinel.api.dependencies import CurrentUserDep, DbDep
from sentinel.api.schemas import AuditEventOut, AuditPage, AuditSummary
from sentinel.audit.queries import (
    EventFilter,
    count_calls,
    count_pending_approvals,
    find_events,
)
from sentinel.policy.model import Effect

router = APIRouter(prefix="/audit", tags=["audit"])

Text = Annotated[str | None, Query(max_length=200, pattern=r"^[^\x00]*$")]


@router.get("/events")
async def list_events(
    user: CurrentUserDep,
    db: DbDep,
    action: Text = None,
    decision: Effect | None = None,
    execution: Literal["not_run", "running", "succeeded", "tool_error", "unknown"] | None = None,
    actor: Text = None,
    tool: Text = None,
    approval_id: uuid.UUID | None = None,
    search: Text = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> AuditPage:
    """Newest first. Administrators see everything; others see events about their own agents."""
    wanted = EventFilter(
        action=action,
        decision=decision,
        execution=execution,
        actor=actor,
        tool=tool,
        approval_id=approval_id,
        search=search,
        since=since,
        until=until,
    )
    # One more than asked for shows whether another page exists.
    rows = await find_events(db, user, wanted, limit + 1, before)
    page = [AuditEventOut.from_row(row) for row in rows[:limit]]
    return AuditPage(events=page, next_before=page[-1].id if len(rows) > limit else None)


@router.get("/summary")
async def summary(
    user: CurrentUserDep, db: DbDep, hours: Annotated[int, Query(ge=1, le=720)] = 24
) -> AuditSummary:
    """Tool calls by decision over a recent period, and approvals waiting now."""
    counts = await count_calls(db, user, timedelta(hours=hours))
    return AuditSummary(
        hours=hours,
        total=sum(counts.values()),
        allowed=counts[Effect.ALLOW],
        denied=counts[Effect.DENY],
        held=counts[Effect.REQUIRE_APPROVAL],
        pending_approvals=await count_pending_approvals(db, user),
    )
