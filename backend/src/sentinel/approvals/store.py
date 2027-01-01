"""Approval requests in the database.

A request moves one way only: pending -> rejected, blocked or executing -> an outcome. Every step is
a single UPDATE that names the status it expects, so of several simultaneous attempts exactly one
succeeds and the others change nothing.

The functions here leave committing to the caller, who adds the matching audit event first.
"""

import json
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from sentinel.auth.service import AgentIdentity
from sentinel.db.models import ApiKey, ApprovalRequest, ApprovalStatus
from sentinel.policy.engine import Decision

MAX_PENDING_PER_KEY = 20


class TooManyPendingError(Exception):
    """An agent has too many requests waiting, which would bury the ones that matter."""


def same_arguments(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Compare as JSON. Python's == would treat true and 1 as equal."""
    return json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


async def open_request(
    db: AsyncSession,
    agent: AgentIdentity,
    tool: str,
    arguments: dict[str, Any],
    decision: Decision,
    time_to_live: timedelta,
) -> ApprovalRequest:
    """Record a call that needs approval. Repeating a waiting call returns the same request."""
    # Agents often retry. Locking the key makes their parallel retries take turns here.
    await db.execute(select(ApiKey.id).where(ApiKey.id == agent.api_key_id).with_for_update())
    waiting = (
        await db.scalars(
            select(ApprovalRequest).where(
                ApprovalRequest.api_key_id == agent.api_key_id,
                ApprovalRequest.effective_status == ApprovalStatus.PENDING,
            )
        )
    ).all()
    for request in waiting:
        if request.tool == tool and same_arguments(request.arguments, arguments):
            return request
    if len(waiting) >= MAX_PENDING_PER_KEY:
        raise TooManyPendingError

    request = ApprovalRequest(
        user_id=agent.user_id,
        api_key_id=agent.api_key_id,
        tool=tool,
        arguments=arguments,
        policy=decision.policy,
        reason=decision.reason,
        status=ApprovalStatus.PENDING,
        expires_at=func.now() + time_to_live,
    )
    db.add(request)
    await db.flush()
    await db.refresh(request)
    return request


async def get_request(db: AsyncSession, request_id: uuid.UUID) -> ApprovalRequest | None:
    return await db.scalar(
        select(ApprovalRequest)
        .where(ApprovalRequest.id == request_id)
        .options(*with_people())
        .execution_options(populate_existing=True)
    )


def with_people() -> tuple[Any, ...]:
    """Load the accounts behind a request, which it shows by name."""
    return (
        joinedload(ApprovalRequest.user),
        joinedload(ApprovalRequest.api_key),
        joinedload(ApprovalRequest.decided_by),
    )


async def decide(
    db: AsyncSession,
    request_id: uuid.UUID,
    status: ApprovalStatus,
    decided_by_id: uuid.UUID,
    note: str | None = None,
) -> bool:
    """Take a request out of the queue. False if it was already decided or has expired."""
    result = await db.execute(
        update(ApprovalRequest)
        .where(
            ApprovalRequest.id == request_id,
            ApprovalRequest.status == ApprovalStatus.PENDING,
            ApprovalRequest.expires_at > func.now(),
        )
        .values(status=status, decided_by_id=decided_by_id, decided_at=func.now(), note=note)
        .returning(ApprovalRequest.id)
        .execution_options(synchronize_session=False)
    )
    return result.scalar_one_or_none() is not None


async def record_outcome(
    db: AsyncSession, request_id: uuid.UUID, status: ApprovalStatus, result: dict[str, Any]
) -> None:
    await db.execute(
        update(ApprovalRequest)
        .where(ApprovalRequest.id == request_id, ApprovalRequest.status == ApprovalStatus.EXECUTING)
        .values(status=status, result=result, finished_at=func.now())
        .execution_options(synchronize_session=False)
    )
