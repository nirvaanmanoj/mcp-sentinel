from typing import Any

import anyio
import pytest
from httpx2 import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.db.models import Role, User
from tests.conftest import PASSWORD, Account, AccountFactory

pytestmark = pytest.mark.anyio

NEW_USER: dict[str, Any] = {
    "email": "New@Example.com",
    "display_name": "New User",
    "password": PASSWORD,
    "role": "viewer",
}


async def test_admin_creates_a_user_who_can_log_in(client: AsyncClient, admin: Account) -> None:
    response = await client.post("/api/v1/users", headers=admin.headers, json=NEW_USER)
    assert response.status_code == 201
    assert response.json()["email"] == "new@example.com"
    assert "password" not in response.text

    login = await client.post(
        "/api/v1/auth/login", json={"email": "new@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200
    listed = await client.get("/api/v1/users", headers=admin.headers)
    assert {user["email"] for user in listed.json()} == {admin.email, "new@example.com"}


async def test_duplicate_email_conflicts(client: AsyncClient, admin: Account) -> None:
    body = NEW_USER | {"email": admin.email.upper()}
    response = await client.post("/api/v1/users", headers=admin.headers, json=body)
    assert response.status_code == 409


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"password": "short"},
        {"role": "superuser"},
        {"display_name": "   "},
        {"display_name": "nul\x00byte"},
        {"is_superuser": True},
    ],
)
async def test_invalid_user_is_rejected(
    client: AsyncClient, admin: Account, change: dict[str, Any]
) -> None:
    response = await client.post("/api/v1/users", headers=admin.headers, json=NEW_USER | change)
    assert response.status_code == 422


@pytest.mark.parametrize("role", [Role.DEVELOPER, Role.VIEWER])
async def test_only_admins_manage_users(
    client: AsyncClient, admin: Account, make_account: AccountFactory, role: Role
) -> None:
    account = await make_account(role)
    responses = [
        await client.get("/api/v1/users", headers=account.headers),
        await client.post("/api/v1/users", headers=account.headers, json=NEW_USER),
        await client.patch(
            f"/api/v1/users/{account.id}", headers=account.headers, json={"role": "admin"}
        ),
    ]
    assert [response.status_code for response in responses] == [403, 403, 403]


async def test_role_change_applies_to_existing_sessions(
    client: AsyncClient, admin: Account, developer: Account
) -> None:
    assert (await client.get("/api/v1/users", headers=developer.headers)).status_code == 403
    await client.patch(
        f"/api/v1/users/{developer.id}", headers=admin.headers, json={"role": "admin"}
    )
    assert (await client.get("/api/v1/users", headers=developer.headers)).status_code == 200


async def test_deactivated_user_is_locked_out(
    client: AsyncClient, admin: Account, developer: Account
) -> None:
    response = await client.patch(
        f"/api/v1/users/{developer.id}", headers=admin.headers, json={"is_active": False}
    )
    assert response.json()["is_active"] is False
    assert (await client.get("/api/v1/auth/me", headers=developer.headers)).status_code == 401
    login = await client.post(
        "/api/v1/auth/login", json={"email": developer.email, "password": PASSWORD}
    )
    assert login.status_code == 401


async def test_updating_an_unknown_user(client: AsyncClient, admin: Account) -> None:
    response = await client.patch(
        "/api/v1/users/00000000-0000-0000-0000-000000000000", headers=admin.headers, json={}
    )
    assert response.status_code == 404


@pytest.mark.parametrize("change", [{"role": "viewer"}, {"is_active": False}])
async def test_last_admin_cannot_be_removed(
    client: AsyncClient, admin: Account, change: dict[str, Any]
) -> None:
    response = await client.patch(f"/api/v1/users/{admin.id}", headers=admin.headers, json=change)
    assert response.status_code == 409


async def test_simultaneous_demotions_cannot_remove_every_admin(
    client: AsyncClient, admin: Account, make_account: AccountFactory, db: AsyncSession
) -> None:
    second = await make_account(Role.ADMIN, "second@example.com")
    statuses: list[int] = []

    async def demote_second() -> None:
        response = await client.patch(
            f"/api/v1/users/{second.id}", headers=second.headers, json={"role": "viewer"}
        )
        statuses.append(response.status_code)

    # Hold the first demotion open, uncommitted, while the second request arrives. It must wait
    # for the outcome; without the row lock it would see two administrators and go ahead.
    await db.execute(update(User).where(User.email == admin.email).values(role=Role.VIEWER))
    async with anyio.create_task_group() as group:
        group.start_soon(demote_second)
        await anyio.sleep(0.3)
        await db.commit()

    assert statuses == [409]
