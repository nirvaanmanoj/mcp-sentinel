"""Dashboard login."""

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, status

from sentinel.api.dependencies import (
    CurrentUserDep,
    DbDep,
    SessionDep,
    SettingsDep,
    count_password_attempt,
)
from sentinel.api.schemas import (
    CurrentUser,
    LoginRequest,
    LoginResponse,
    PasswordChange,
    UserOut,
)
from sentinel.audit.recorder import Actor, record
from sentinel.auth.credentials import hash_password, verify_password
from sentinel.auth.permissions import ROLE_PERMISSIONS
from sentinel.auth.service import end_all_sessions, log_in

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, db: DbDep, settings: SettingsDep
) -> LoginResponse:
    clear_attempts = count_password_attempt(request, body.email)
    result = await log_in(
        db,
        body.email,
        body.password.get_secret_value(),
        timedelta(hours=settings.session_ttl_hours),
    )
    if result is None:
        # One message for every cause, so it does not reveal which accounts exist.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    clear_attempts()
    token, session = result
    return LoginResponse(
        access_token=token,
        expires_at=session.expires_at,
        user=UserOut.model_validate(session.user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(session: SessionDep, db: DbDep) -> None:
    await db.delete(session)
    await db.commit()


@router.get("/me")
async def me(user: CurrentUserDep) -> CurrentUser:
    return CurrentUser(
        **UserOut.model_validate(user).model_dump(),
        permissions=sorted(ROLE_PERMISSIONS[user.role]),
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange, request: Request, user: CurrentUserDep, db: DbDep
) -> None:
    """Change your password. Ends every session, including this one."""
    clear_attempts = count_password_attempt(request, user.email)
    if not await verify_password(user.password_hash, body.current_password.get_secret_value()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    clear_attempts()
    user.password_hash = await hash_password(body.new_password.get_secret_value())
    await end_all_sessions(db, user.id)
    record(db, Actor.from_user(user), "user.password_changed", resource=user.email)
    await db.commit()
