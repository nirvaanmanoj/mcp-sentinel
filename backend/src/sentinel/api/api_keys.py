"""API keys for AI agents.

Developers manage their own keys; administrators manage everyone's.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.dependencies import DbDep, require
from sentinel.api.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut
from sentinel.audit.recorder import Actor, record
from sentinel.auth.permissions import Permission, has_permission
from sentinel.auth.service import issue_api_key
from sentinel.db.models import ApiKey, User

router = APIRouter(prefix="/api-keys", tags=["api keys"])

KeyManagerDep = Annotated[User, Depends(require(Permission.MANAGE_OWN_API_KEYS))]


@router.get("")
async def list_api_keys(user: KeyManagerDep, db: DbDep) -> list[ApiKeyOut]:
    query = select(ApiKey).order_by(ApiKey.created_at.desc(), ApiKey.id)
    if not has_permission(user.role, Permission.MANAGE_ALL_API_KEYS):
        query = query.where(ApiKey.user_id == user.id)
    return [ApiKeyOut.model_validate(api_key) for api_key in await db.scalars(query)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_api_key(body: ApiKeyCreate, user: KeyManagerDep, db: DbDep) -> ApiKeyCreated:
    """Create a key. The response is the only time the full key is shown."""
    if body.expires_at is not None and body.expires_at <= datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "expires_at must be in the future")

    owner = user
    if body.user_id is not None and body.user_id != user.id:
        if not has_permission(user.role, Permission.MANAGE_ALL_API_KEYS):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only create keys for yourself")
        found = await db.get(User, body.user_id)
        if found is None or not found.is_active:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No active user with that ID")
        owner = found

    raw_key, api_key = issue_api_key(owner, body.name, body.expires_at)
    db.add(api_key)
    await db.flush()
    _record_change(db, api_key, user, "created", owner=owner.email)
    await db.commit()
    await db.refresh(api_key)
    return ApiKeyCreated(**ApiKeyOut.model_validate(api_key).model_dump(), key=raw_key)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(key_id: uuid.UUID, user: KeyManagerDep, db: DbDep) -> None:
    """Revoke a key immediately. The record is kept, so past activity stays attributable."""
    api_key = await db.get(ApiKey, key_id)
    may_see = api_key is not None and (
        api_key.user_id == user.id or has_permission(user.role, Permission.MANAGE_ALL_API_KEYS)
    )
    if api_key is None or not may_see:
        # The same answer for both, so other people's key IDs cannot be discovered.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    if api_key.revoked_at is None:
        api_key.revoked_at = func.now()
        _record_change(db, api_key, user, "revoked")
        await db.commit()


def _record_change(
    db: AsyncSession, api_key: ApiKey, user: User, action: str, **details: str
) -> None:
    record(
        db,
        Actor.from_user(user),
        f"api_key.{action}",
        resource=api_key.name,
        details={"id": str(api_key.id), "prefix": api_key.prefix, **details},
    )
