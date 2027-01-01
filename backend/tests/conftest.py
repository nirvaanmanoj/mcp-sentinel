"""Tests run against a real PostgreSQL database, because constraints and locks matter here."""

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx2 import (
    ASGITransport,
    AsyncBaseTransport,
    AsyncClient,
    ConnectError,
    Request,
    Response,
)
from pydantic import AnyHttpUrl, SecretStr
from sqlalchemy import create_engine, insert, make_url, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.credentials import hash_password
from sentinel.config import Environment, Settings
from sentinel.db.models import Policy, Role, User
from sentinel.main import create_app
from sentinel_sandbox.filesystem import VirtualFilesystem
from sentinel_sandbox.server import create_app as create_sandbox

PASSWORD = "correct-horse-battery"
TOOL_SERVER_TOKEN = "test-tool-server-token-0123456789"


@dataclass
class Account:
    """A user plus the headers that authenticate as them."""

    id: str
    email: str
    headers: dict[str, str]


AccountFactory = Callable[..., Awaitable[Account]]


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def settings() -> Settings:
    url = os.environ.get(
        "TEST_DATABASE_URL", "postgresql://sentinel:sentinel@localhost/sentinel_test"
    )
    if not (make_url(url).database or "").endswith("_test"):
        pytest.exit("TEST_DATABASE_URL must name a database ending in _test: tests erase it")
    return Settings(
        _env_file=None,
        environment=Environment.TEST,
        database_url=SecretStr(url),
        tool_server_url=AnyHttpUrl("http://sandbox/mcp"),
        tool_server_token=SecretStr(TOOL_SERVER_TOKEN),
        cors_origins=["https://dashboard.example.com"],
    )


@pytest.fixture(scope="session")
def alembic_config(settings: Settings) -> Config:
    config = Config(Path(__file__).parent.parent / "alembic.ini")
    config.attributes["database_url"] = settings.database_url.get_secret_value()
    return config


@pytest.fixture(scope="session")
def migrated_database(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


@pytest.fixture(scope="session")
def default_policies(settings: Settings, migrated_database: None) -> list[dict[str, Any]]:
    """The policies a new installation starts with."""
    engine = create_engine(settings.database_url.get_secret_value())
    with engine.connect() as connection:
        rows = [dict(row) for row in connection.execute(select(Policy.__table__)).mappings()]
    engine.dispose()
    return rows


class RecordingTransport(AsyncBaseTransport):
    """Delivers requests to an in-process app and remembers them."""

    def __init__(self, app: Any) -> None:
        self._inner = ASGITransport(app=app)
        self.requests: list[Request] = []
        self.delay = 0.0
        self.down = False

    async def handle_async_request(self, request: Request) -> Response:
        if self.down:
            raise ConnectError("connection refused")
        self.requests.append(request)
        await anyio.sleep(self.delay)
        return await self._inner.handle_async_request(request)

    def tool_calls(self) -> int:
        return sum(b'"tools/call"' in request.content for request in self.requests)


@pytest.fixture
def files() -> VirtualFilesystem:
    return VirtualFilesystem()


@pytest.fixture
async def sandbox(files: VirtualFilesystem) -> AsyncIterator[RecordingTransport]:
    app = create_sandbox(TOOL_SERVER_TOKEN, files)
    async with app.router.lifespan_context(app):
        yield RecordingTransport(app)


@pytest.fixture
async def app(
    settings: Settings, sandbox: RecordingTransport, default_policies: list[dict[str, Any]]
) -> AsyncIterator[FastAPI]:
    app = create_app(settings, tool_server_transport=sandbox)
    async with app.state.engine.begin() as connection:
        await connection.execute(text("TRUNCATE users, user_sessions, api_keys, approval_requests"))
        # Only the tables' owner can do this, which is what makes the log append-only.
        for action in ("DISABLE", "ENABLE"):
            for table in ("audit_events", "audit_outcomes"):
                await connection.execute(text(f"ALTER TABLE {table} {action} TRIGGER append_only"))
            if action == "DISABLE":
                await connection.execute(text("TRUNCATE audit_events, audit_outcomes"))
        # Put back the migration's policies, which a test may have changed.
        await connection.execute(text("TRUNCATE policies"))
        await connection.execute(insert(Policy), default_policies)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.fixture
async def db(app: FastAPI) -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@pytest.fixture
def make_account(client: AsyncClient, db: AsyncSession) -> AccountFactory:
    async def make(role: Role, email: str | None = None) -> Account:
        email = email or f"{role}@example.com"
        user = User(
            email=email,
            display_name=role.title(),
            password_hash=await hash_password(PASSWORD),
            role=role,
        )
        db.add(user)
        await db.commit()
        response = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        token = response.json()["access_token"]
        return Account(str(user.id), email, {"Authorization": f"Bearer {token}"})

    return make


@pytest.fixture
async def admin(make_account: AccountFactory) -> Account:
    return await make_account(Role.ADMIN)


@pytest.fixture
async def developer(make_account: AccountFactory) -> Account:
    return await make_account(Role.DEVELOPER)


@pytest.fixture
async def viewer(make_account: AccountFactory) -> Account:
    return await make_account(Role.VIEWER)
