"""Configuration, migrations, health, logging and other cross-cutting behaviour."""

import json
import logging

import pytest
from alembic import command
from alembic.config import Config
from httpx2 import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.throttle import AttemptThrottle, TooManyAttemptsError
from sentinel.bootstrap import ensure_admin
from sentinel.config import Settings
from sentinel.db.models import Role, User
from sentinel.logging import JsonFormatter
from sentinel.main import create_app
from tests.conftest import PASSWORD

URL = "postgresql://user:hunter2@db.example.com/app"


def make_settings(**values: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": URL,
        "tool_server_url": "http://sandbox/mcp",
        "tool_server_token": "hunter2" * 5,
    }
    return Settings(_env_file=None, **(defaults | values))  # type: ignore[arg-type]


@pytest.mark.usefixtures("migrated_database")
def test_models_match_migrations(alembic_config: Config) -> None:
    command.check(alembic_config)


def test_settings_normalise_and_hide_the_database_url() -> None:
    settings = make_settings(cors_origins="https://a.example.com/, https://b.example.com")
    assert settings.database_url.get_secret_value().startswith("postgresql+psycopg://")
    assert "hunter2" not in repr(settings)
    assert settings.cors_origins == ["https://a.example.com", "https://b.example.com"]


@pytest.mark.parametrize(
    "values",
    [
        {"database_url": "sqlite:///app.db"},
        {"cors_origins": "*"},
        {"tool_server_token": "short"},
        {"bootstrap_admin_email": "admin@example.com"},
    ],
)
def test_unsafe_settings_are_refused(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_throttle_window_slides() -> None:
    now = 0.0
    throttle = AttemptThrottle(max_attempts=2, window_seconds=10, clock=lambda: now)
    throttle.register("a")
    now = 5
    throttle.register("a")
    with pytest.raises(TooManyAttemptsError):
        throttle.register("a")
    now = 10
    throttle.register("a")  # the first attempt has expired
    with pytest.raises(TooManyAttemptsError):
        throttle.register("a")
    throttle.reset("a")
    throttle.register("a")


def test_logs_are_json_with_extra_fields() -> None:
    record = logging.makeLogRecord({"msg": "hello %s", "args": ("x",), "tool": "read_file"})
    entry = json.loads(JsonFormatter().format(record))
    assert entry["message"] == "hello x"
    assert entry["tool"] == "read_file"


@pytest.mark.anyio
async def test_health(client: AsyncClient) -> None:
    assert (await client.get("/health/live")).status_code == 200
    assert (await client.get("/health/ready")).status_code == 200


@pytest.mark.anyio
async def test_readiness_fails_without_a_database() -> None:
    app = create_app(make_settings(database_url="postgresql://x:y@127.0.0.1:1/none"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health/live")).status_code == 200
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


@pytest.mark.anyio
async def test_cors_admits_only_configured_origins(client: AsyncClient) -> None:
    def preflight(origin: str) -> dict[str, str]:
        return {"Origin": origin, "Access-Control-Request-Method": "POST"}

    allowed = await client.options(
        "/api/v1/auth/login", headers=preflight("https://dashboard.example.com")
    )
    assert allowed.headers["Access-Control-Allow-Origin"] == "https://dashboard.example.com"
    refused = await client.options("/api/v1/auth/login", headers=preflight("https://evil.test"))
    assert "Access-Control-Allow-Origin" not in refused.headers


@pytest.mark.anyio
async def test_request_id_is_generated_not_trusted(client: AsyncClient) -> None:
    response = await client.get("/health/live", headers={"X-Request-ID": "forged"})
    assert len(response.headers["X-Request-ID"]) == 32


@pytest.mark.anyio
async def test_bootstrap_creates_one_admin_then_does_nothing(db: AsyncSession) -> None:
    def configured(email: str) -> Settings:
        return make_settings(
            bootstrap_admin_email=email, bootstrap_admin_password=SecretStr(PASSWORD)
        )

    assert await ensure_admin(db, make_settings()) is False
    assert await ensure_admin(db, configured("First@Example.com")) is True
    assert await ensure_admin(db, configured("second@example.com")) is False
    users = (await db.scalars(select(User))).all()
    assert [(user.email, user.role) for user in users] == [("first@example.com", Role.ADMIN)]


@pytest.mark.anyio
async def test_bootstrap_refuses_a_weak_password(db: AsyncSession) -> None:
    settings = make_settings(
        bootstrap_admin_email="admin@example.com", bootstrap_admin_password=SecretStr("admin")
    )
    with pytest.raises(ValidationError):
        await ensure_admin(db, settings)
