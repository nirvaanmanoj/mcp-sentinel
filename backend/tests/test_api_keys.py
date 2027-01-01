from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.credentials import hash_token
from sentinel.db.models import ApiKey
from tests.conftest import Account

pytestmark = pytest.mark.anyio


async def create_key(client: AsyncClient, account: Account, **body: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/api-keys", headers=account.headers, json={"name": "agent", **body}
    )
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


async def identify(client: AsyncClient, key: str) -> Any:
    return await client.get("/api/v1/gateway/identity", headers={"Authorization": f"Bearer {key}"})


async def test_key_identifies_its_owner(client: AsyncClient, developer: Account) -> None:
    created = await create_key(client, developer)
    response = await identify(client, created["key"])
    assert response.status_code == 200
    assert response.json() == {
        "user_id": developer.id,
        "user_email": developer.email,
        "role": "developer",
        "api_key_id": created["id"],
        "api_key_name": "agent",
    }


async def test_full_key_is_shown_once_and_never_stored(
    client: AsyncClient, developer: Account, db: AsyncSession
) -> None:
    created = await create_key(client, developer)
    listed = await client.get("/api/v1/api-keys", headers=developer.headers)
    assert created["key"] not in listed.text
    assert created["key"].startswith(listed.json()[0]["prefix"])
    assert listed.json()[0]["last_used_at"] is None
    assert await db.scalar(select(ApiKey.key_hash)) == hash_token(created["key"])


async def test_use_is_recorded(client: AsyncClient, developer: Account) -> None:
    created = await create_key(client, developer)
    await identify(client, created["key"])
    listed = await client.get("/api/v1/api-keys", headers=developer.headers)
    assert listed.json()[0]["last_used_at"] is not None


async def test_credentials_are_not_interchangeable(client: AsyncClient, admin: Account) -> None:
    """An agent, even with an admin's key, must not reach the API that controls it."""
    key = (await create_key(client, admin))["key"]
    as_agent = {"Authorization": f"Bearer {key}"}
    for path in ("/auth/me", "/users", "/api-keys"):
        assert (await client.get(f"/api/v1{path}", headers=as_agent)).status_code == 401
    response = await client.get("/api/v1/gateway/identity", headers=admin.headers)
    assert response.status_code == 401


async def test_revoked_key_stops_working(client: AsyncClient, developer: Account) -> None:
    created = await create_key(client, developer)
    path = f"/api/v1/api-keys/{created['id']}"
    assert (await client.delete(path, headers=developer.headers)).status_code == 204
    assert (await identify(client, created["key"])).status_code == 401
    # Revoking again is harmless, and the record survives.
    assert (await client.delete(path, headers=developer.headers)).status_code == 204
    listed = await client.get("/api/v1/api-keys", headers=developer.headers)
    assert listed.json()[0]["revoked_at"] is not None


async def test_expired_key_stops_working(
    client: AsyncClient, developer: Account, db: AsyncSession
) -> None:
    expires_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    created = await create_key(client, developer, expires_at=expires_at)
    assert (await identify(client, created["key"])).status_code == 200
    await db.execute(update(ApiKey).values(expires_at=func.now()))
    await db.commit()
    assert (await identify(client, created["key"])).status_code == 401


async def test_key_follows_its_owners_role_and_status(
    client: AsyncClient, admin: Account, developer: Account
) -> None:
    key = (await create_key(client, developer))["key"]
    path = f"/api/v1/users/{developer.id}"
    await client.patch(path, headers=admin.headers, json={"role": "viewer"})
    assert (await identify(client, key)).json()["role"] == "viewer"
    await client.patch(path, headers=admin.headers, json={"is_active": False})
    assert (await identify(client, key)).status_code == 401


@pytest.mark.parametrize("expires_at", ["2020-01-01T00:00:00Z", "2999-01-01T00:00:00"])
async def test_past_or_zoneless_expiry_is_rejected(
    client: AsyncClient, developer: Account, expires_at: str
) -> None:
    response = await client.post(
        "/api/v1/api-keys",
        headers=developer.headers,
        json={"name": "agent", "expires_at": expires_at},
    )
    assert response.status_code in (400, 422)


async def test_developers_see_and_revoke_only_their_own(
    client: AsyncClient, admin: Account, developer: Account
) -> None:
    admins_key = await create_key(client, admin)
    own_key = await create_key(client, developer)

    listed = await client.get("/api/v1/api-keys", headers=developer.headers)
    assert [key["id"] for key in listed.json()] == [own_key["id"]]
    path = f"/api/v1/api-keys/{admins_key['id']}"
    assert (await client.delete(path, headers=developer.headers)).status_code == 404
    assert (await identify(client, admins_key["key"])).status_code == 200


async def test_only_admins_create_keys_for_others(
    client: AsyncClient, admin: Account, developer: Account, viewer: Account
) -> None:
    key = (await create_key(client, admin, user_id=viewer.id))["key"]
    assert (await identify(client, key)).json()["role"] == "viewer"

    response = await client.post(
        "/api/v1/api-keys",
        headers=developer.headers,
        json={"name": "escalation", "user_id": admin.id},
    )
    assert response.status_code == 403


async def test_viewers_cannot_create_keys(client: AsyncClient, viewer: Account) -> None:
    response = await client.post("/api/v1/api-keys", headers=viewer.headers, json={"name": "agent"})
    assert response.status_code == 403
