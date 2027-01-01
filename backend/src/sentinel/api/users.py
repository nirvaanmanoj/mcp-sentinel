"""User administration. Administrators only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.dependencies import DbDep, require
from sentinel.api.schemas import UserCreate, UserOut, UserUpdate
from sentinel.audit.recorder import Actor, record
from sentinel.auth.credentials import hash_password
from sentinel.auth.permissions import Permission
from sentinel.auth.service import end_all_sessions
from sentinel.db.models import Role, User

router = APIRouter(prefix="/users", tags=["users"])

AdminDep = Annotated[User, Depends(require(Permission.MANAGE_USERS))]


@router.get("")
async def list_users(_: AdminDep, db: DbDep) -> list[UserOut]:
    users = await db.scalars(select(User).order_by(User.created_at, User.id))
    return [UserOut.model_validate(user) for user in users]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, admin: AdminDep, db: DbDep) -> UserOut:
    user = User(
        email=body.email,
        display_name=body.display_name,
        password_hash=await hash_password(body.password.get_secret_value()),
        role=body.role,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "That email is already in use") from error
    details = {"id": str(user.id), "role": body.role}
    record(db, Actor.from_user(admin), "user.created", resource=user.email, details=details)
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/{user_id}")
async def update_user(user_id: uuid.UUID, body: UserUpdate, admin: AdminDep, db: DbDep) -> UserOut:
    """Change a user. Deactivating one ends their sessions and disables their API keys."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    if body.role not in (None, Role.ADMIN) or body.is_active is False:
        await _ensure_another_admin_remains(db, user.id)
    changes = {}
    for name, new in body.model_dump(exclude_none=True).items():
        old = getattr(user, name)
        if new != old:
            changes[name] = {"from": old, "to": new}
            setattr(user, name, new)
    if body.is_active is False:
        await end_all_sessions(db, user.id)
    if changes:
        details = {"id": str(user.id), **changes}
        record(db, Actor.from_user(admin), "user.updated", resource=user.email, details=details)
    await db.commit()
    return UserOut.model_validate(user)


async def _ensure_another_admin_remains(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Prevent locking everyone out.

    The row locks make simultaneous requests wait their turn, so two administrators cannot
    demote each other at the same moment and leave none.
    """
    admin_ids = await db.scalars(
        select(User.id)
        .where(User.role == Role.ADMIN, User.is_active)
        .order_by(User.id)
        .with_for_update()
    )
    if set(admin_ids) == {user_id}:
        raise HTTPException(status.HTTP_409_CONFLICT, "This is the last active administrator")
