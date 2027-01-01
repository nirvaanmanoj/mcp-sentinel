import pytest
from httpx2 import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.credentials import hash_token
from sentinel.db.models import User, UserSession
from tests.conftest import PASSWORD, Account

pytestmark = pytest.mark.anyio

NEW_PASSWORD = "a-different-passphrase"


async def log_in(client: AsyncClient, email: str, password: str) -> int:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return response.status_code


async def test_login_gives_a_working_session(client: AsyncClient, developer: Account) -> None:
    response = await client.get("/api/v1/auth/me", headers=developer.headers)
    assert response.status_code == 200
    assert response.json()["email"] == developer.email
    assert response.json()["permissions"] == ["api_keys:manage_own"]
    assert "password" not in response.text


async def test_login_ignores_email_case(client: AsyncClient, developer: Account) -> None:
    assert await log_in(client, "Developer@Example.com", PASSWORD) == 200


async def test_wrong_password_and_unknown_email_look_the_same(
    client: AsyncClient, developer: Account
) -> None:
    wrong = await client.post(
        "/api/v1/auth/login", json={"email": developer.email, "password": "nope"}
    )
    unknown = await client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_password_guessing_is_throttled_even_for_the_right_password(
    client: AsyncClient, developer: Account, admin: Account
) -> None:
    for _ in range(5):
        assert await log_in(client, developer.email, "nope") == 401
    response = await client.post(
        "/api/v1/auth/login", json={"email": developer.email, "password": PASSWORD}
    )
    assert response.status_code == 429
    assert 1 <= int(response.headers["Retry-After"]) <= 61
    # Other accounts are unaffected.
    assert await log_in(client, admin.email, PASSWORD) == 200


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer mcpsess_invented"},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic YWRtaW46YWRtaW4="},
    ],
)
async def test_bad_credentials_are_rejected(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_expired_session_is_rejected(
    client: AsyncClient, developer: Account, db: AsyncSession
) -> None:
    await db.execute(update(UserSession).values(expires_at=func.now()))
    await db.commit()
    assert (await client.get("/api/v1/auth/me", headers=developer.headers)).status_code == 401


async def test_logout_ends_only_this_session(client: AsyncClient, developer: Account) -> None:
    other = await client.post(
        "/api/v1/auth/login", json={"email": developer.email, "password": PASSWORD}
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}

    assert (await client.post("/api/v1/auth/logout", headers=developer.headers)).status_code == 204
    assert (await client.get("/api/v1/auth/me", headers=developer.headers)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=other_headers)).status_code == 200


async def test_changing_password_ends_sessions(client: AsyncClient, developer: Account) -> None:
    response = await client.post(
        "/api/v1/auth/change-password",
        headers=developer.headers,
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 204
    assert (await client.get("/api/v1/auth/me", headers=developer.headers)).status_code == 401
    assert await log_in(client, developer.email, PASSWORD) == 401
    assert await log_in(client, developer.email, NEW_PASSWORD) == 200


async def test_changing_password_needs_the_current_one(
    client: AsyncClient, developer: Account
) -> None:
    response = await client.post(
        "/api/v1/auth/change-password",
        headers=developer.headers,
        json={"current_password": "wrong", "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 400
    assert await log_in(client, developer.email, PASSWORD) == 200


async def test_rejected_passwords_are_not_echoed(client: AsyncClient, developer: Account) -> None:
    response = await client.post(
        "/api/v1/auth/change-password",
        headers=developer.headers,
        json={"current_password": PASSWORD, "new_password": "tooshort"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "new_password"]
    assert "tooshort" not in response.text


async def test_secrets_are_stored_only_as_hashes(
    client: AsyncClient, developer: Account, db: AsyncSession
) -> None:
    token = developer.headers["Authorization"].removeprefix("Bearer ")
    assert await db.scalar(select(UserSession.token_hash)) == hash_token(token)
    password_hash = await db.scalar(select(User.password_hash))
    assert password_hash is not None
    assert password_hash.startswith("$argon2id$")
