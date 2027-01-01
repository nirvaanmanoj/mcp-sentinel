"""The approval queue. Administrators decide; everyone else can follow their own requests."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.dependencies import CurrentUserDep, DbDep, require
from sentinel.api.schemas import ApprovalOut, Rejection
from sentinel.approvals import store
from sentinel.auth.permissions import Permission, has_permission
from sentinel.db.models import ApprovalRequest, ApprovalStatus, User
from sentinel.gateway.service import GatewayService
from sentinel.gateway.tool_server import ToolServerError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/approvals", tags=["approvals"])

ApproverDep = Annotated[User, Depends(require(Permission.DECIDE_APPROVALS))]


@router.get("")
async def list_approvals(
    user: CurrentUserDep,
    db: DbDep,
    status: ApprovalStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[ApprovalOut]:
    """Newest first."""
    query = (
        select(ApprovalRequest)
        .options(*store.with_people())
        .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id)
        .limit(limit)
        .offset(offset)
    )
    if not has_permission(user.role, Permission.DECIDE_APPROVALS):
        query = query.where(ApprovalRequest.user_id == user.id)
    if status is not None:
        query = query.where(ApprovalRequest.effective_status == status)
    return [ApprovalOut.from_row(row) for row in await db.scalars(query)]


@router.get("/{request_id}")
async def get_approval(request_id: uuid.UUID, user: CurrentUserDep, db: DbDep) -> ApprovalOut:
    row = await _get(db, request_id)
    if row.user_id != user.id and not has_permission(user.role, Permission.DECIDE_APPROVALS):
        raise _not_found()
    return ApprovalOut.from_row(row)


@router.post("/{request_id}/approve")
async def approve(
    request_id: uuid.UUID, user: ApproverDep, db: DbDep, request: Request
) -> ApprovalOut:
    """Approve a request and run it. Answers once it has finished.

    The call is checked again first. If it is no longer permitted, its status becomes `blocked`
    and it does not run.
    """
    row = await _get(db, request_id)
    service: GatewayService = request.app.state.gateway_service
    try:
        decided = await service.run_approved(row, user.id)
    except ToolServerError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The tool server is unavailable. The request is still waiting.",
        ) from error
    if not decided:
        raise _already_decided()
    return ApprovalOut.from_row(await _get(db, request_id))


@router.post("/{request_id}/reject")
async def reject(
    request_id: uuid.UUID, body: Rejection, user: ApproverDep, db: DbDep
) -> ApprovalOut:
    """Refuse a request. It can never run afterwards. The agent can see the note."""
    await _get(db, request_id)
    if not await store.decide(db, request_id, ApprovalStatus.REJECTED, user.id, body.note):
        raise _already_decided()
    logger.info("approval rejected", extra={"approval_id": request_id, "user_id": user.id})
    return ApprovalOut.from_row(await _get(db, request_id))


async def _get(db: AsyncSession, request_id: uuid.UUID) -> ApprovalRequest:
    row = await store.get_request(db, request_id)
    if row is None:
        raise _not_found()
    return row


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Approval request not found")


def _already_decided() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT, "This request was already decided or has expired"
    )
