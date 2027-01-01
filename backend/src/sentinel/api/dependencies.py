"""Shared FastAPI dependencies: database access, authentication and authorization."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.permissions import Permission, has_permission
from sentinel.auth.service import AgentIdentity, authenticate_api_key, authenticate_session
from sentinel.auth.throttle import AttemptThrottle, TooManyAttemptsError
from sentinel.config import Settings
from sentinel.db.models import User, UserSession

_session_scheme = HTTPBearer(
    scheme_name="Dashboard session", description="Token from /auth/login", auto_error=False
)
_api_key_scheme = HTTPBearer(
    scheme_name="Agent API key", description="Key starting with mcps_", auto_error=False
)


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as db:
        yield db


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[AsyncSession, Depends(get_db)]


def count_password_attempt(request: Request, account: str) -> Callable[[], None]:
    """Count a password attempt or fail with 429. Call the result once the password is right."""
    throttle: AttemptThrottle = request.app.state.password_throttle
    try:
        throttle.register(account)
    except TooManyAttemptsError as error:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts. Try again shortly.",
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from error
    return lambda: throttle.reset(account)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"}
    )


async def get_current_session(
    db: DbDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_session_scheme)],
) -> UserSession:
    session = await authenticate_session(db, credentials.credentials) if credentials else None
    if session is None:
        raise _unauthorized("Missing, invalid or expired session")
    return session


SessionDep = Annotated[UserSession, Depends(get_current_session)]


def get_current_user(session: SessionDep) -> User:
    return session.user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def require(permission: Permission) -> Callable[[User], Awaitable[User]]:
    """Build a dependency that admits only users whose role grants the permission."""

    async def check(user: CurrentUserDep) -> User:
        if not has_permission(user.role, permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this")
        return user

    return check


async def get_agent_identity(
    db: DbDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_api_key_scheme)],
) -> AgentIdentity:
    identity = await authenticate_api_key(db, credentials.credentials) if credentials else None
    if identity is None:
        raise _unauthorized("Missing, invalid, expired or revoked API key")
    return identity


AgentDep = Annotated[AgentIdentity, Depends(get_agent_identity)]
