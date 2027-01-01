"""Turning credentials into identities.

There are two kinds of credential and they are not interchangeable:

* a session token proves a *human* logged in to the dashboard;
* an API key identifies an *AI agent* at the gateway.

An agent holding an API key therefore cannot call the management API, and so can never approve
its own requests or edit the policies that constrain it.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from sentinel.auth.credentials import (
    API_KEY_PREFIX,
    DISPLAY_PREFIX_LENGTH,
    SESSION_TOKEN_PREFIX,
    generate_token,
    hash_token,
    verify_password,
)
from sentinel.db.models import ApiKey, Role, User, UserSession

_LAST_USED_RESOLUTION = timedelta(minutes=1)


@dataclass(frozen=True)
class AgentIdentity:
    """Who a gateway request is acting for."""

    user_id: uuid.UUID
    user_email: str
    role: Role
    api_key_id: uuid.UUID
    api_key_name: str


async def log_in(
    db: AsyncSession, email: str, password: str, session_ttl: timedelta
) -> tuple[str, UserSession] | None:
    """Check a password and open a session. Returns the raw token once; it is not stored."""
    user = await db.scalar(select(User).where(User.email == email.lower()))
    password_ok = await verify_password(user.password_hash if user else None, password)
    if user is None or not password_ok or not user.is_active:
        return None

    now = datetime.now(UTC)
    await db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= now)
    )
    token = generate_token(SESSION_TOKEN_PREFIX)
    session = UserSession(user=user, token_hash=hash_token(token), expires_at=now + session_ttl)
    db.add(session)
    await db.commit()
    return token, session


async def authenticate_session(db: AsyncSession, token: str) -> UserSession | None:
    """Resolve a session token. Role and active status are read fresh on every request."""
    return await db.scalar(
        select(UserSession)
        .join(UserSession.user)
        .options(contains_eager(UserSession.user))
        .where(
            UserSession.token_hash == hash_token(token),
            UserSession.expires_at > func.now(),
            User.is_active,
        )
    )


async def end_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(delete(UserSession).where(UserSession.user_id == user_id))


def issue_api_key(owner: User, name: str, expires_at: datetime | None) -> tuple[str, ApiKey]:
    """Create a key. The caller shows the raw value once and persists the returned row."""
    raw_key = generate_token(API_KEY_PREFIX)
    api_key = ApiKey(
        user=owner,
        name=name,
        prefix=raw_key[:DISPLAY_PREFIX_LENGTH],
        key_hash=hash_token(raw_key),
        expires_at=expires_at,
    )
    return raw_key, api_key


async def authenticate_api_key(db: AsyncSession, raw_key: str) -> AgentIdentity | None:
    """Resolve an API key, rejecting revoked and expired keys and deactivated owners."""
    api_key = await _find_usable_key(db, ApiKey.key_hash == hash_token(raw_key))
    if api_key is None:
        return None
    # Accurate to a minute, so a busy agent does not cause a write on every call.
    stale_before = datetime.now(UTC) - _LAST_USED_RESOLUTION
    if api_key.last_used_at is None or api_key.last_used_at < stale_before:
        await db.execute(
            update(ApiKey).where(ApiKey.id == api_key.id).values(last_used_at=func.now())
        )
        await db.commit()
    return _identity(api_key)


async def find_agent(db: AsyncSession, api_key_id: uuid.UUID) -> AgentIdentity | None:
    """The agent's identity and role as of now, if its key would still be accepted."""
    api_key = await _find_usable_key(db, ApiKey.id == api_key_id)
    return _identity(api_key) if api_key else None


async def _find_usable_key(db: AsyncSession, which: ColumnElement[bool]) -> ApiKey | None:
    return await db.scalar(
        select(ApiKey)
        .join(ApiKey.user)
        .options(contains_eager(ApiKey.user))
        .where(
            which,
            ApiKey.revoked_at.is_(None),
            or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > func.now()),
            User.is_active,
        )
    )


def _identity(api_key: ApiKey) -> AgentIdentity:
    return AgentIdentity(
        user_id=api_key.user.id,
        user_email=api_key.user.email,
        role=api_key.user.role,
        api_key_id=api_key.id,
        api_key_name=api_key.name,
    )
