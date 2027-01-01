"""Policy management. Everyone signed in may read policies; administrators change them."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.dependencies import DbDep, get_current_user, require
from sentinel.api.schemas import DecisionOut, PolicyOut, PolicyTest
from sentinel.auth.permissions import Permission
from sentinel.db.models import Policy, User
from sentinel.gateway.service import GatewayService
from sentinel.gateway.tool_server import ToolServerError
from sentinel.policy.model import PolicyDefinition

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/policies", tags=["policies"])

PolicyManagerDep = Annotated[User, Depends(require(Permission.MANAGE_POLICIES))]


@router.get("", dependencies=[Depends(get_current_user)])
async def list_policies(db: DbDep) -> list[PolicyOut]:
    policies = await db.scalars(select(Policy).order_by(Policy.name))
    return [PolicyOut.model_validate(policy) for policy in policies]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_policy(body: PolicyDefinition, user: PolicyManagerDep, db: DbDep) -> PolicyOut:
    policy = Policy(**body.model_dump(mode="json"))
    db.add(policy)
    return await _save(db, policy, user, "created")


@router.put("/{policy_id}")
async def replace_policy(
    policy_id: uuid.UUID, body: PolicyDefinition, user: PolicyManagerDep, db: DbDep
) -> PolicyOut:
    """Replace a policy, including whether it is enabled. Applies to the next tool call."""
    policy = await _get(db, policy_id)
    for name, value in body.model_dump(mode="json").items():
        setattr(policy, name, value)
    return await _save(db, policy, user, "changed")


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_policy(policy_id: uuid.UUID, user: PolicyManagerDep, db: DbDep) -> None:
    policy = await _get(db, policy_id)
    await db.delete(policy)
    await db.commit()
    _log_change(policy, user, "deleted")


@router.post("/test", dependencies=[Depends(get_current_user)])
async def try_policies(body: PolicyTest, request: Request) -> DecisionOut:
    """Show what would happen to a call, and why, without running it."""
    service: GatewayService = request.app.state.gateway_service
    try:
        assessment = await service.assess(body.role, body.tool, body.arguments)
    except ToolServerError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The tool server is unavailable"
        ) from error
    return DecisionOut.model_validate(assessment.decision)


async def _get(db: AsyncSession, policy_id: uuid.UUID) -> Policy:
    policy = await db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Policy not found")
    return policy


async def _save(db: AsyncSession, policy: Policy, user: User, action: str) -> PolicyOut:
    try:
        await db.commit()
    except IntegrityError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A policy with that name already exists"
        ) from error
    await db.refresh(policy)
    _log_change(policy, user, action)
    return PolicyOut.model_validate(policy)


def _log_change(policy: Policy, user: User, action: str) -> None:
    logger.info(
        "policy %s",
        action,
        extra={"policy_id": policy.id, "policy": policy.name, "user_id": user.id},
    )
