"""Policies in the running product: the API, the defaults and their effect on agents."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.db.models import Policy, Role
from sentinel_sandbox.filesystem import INITIAL_FILES, VirtualFilesystem
from tests.conftest import Account, AccountFactory, RecordingTransport
from tests.test_gateway import connect, text_of

pytestmark = pytest.mark.anyio

POLICY: dict[str, Any] = {
    "name": "Hide notes",
    "explanation": "Notes are private.",
    "effect": "deny",
    "roles": ["developer"],
    "tools": ["read_*"],
    "paths": ["/public/notes/**"],
    "conditions": [{"argument": "path", "operator": "contains", "value": "todo"}],
    "enabled": True,
}
NOTE = {"path": "/public/notes/todo.txt"}


async def key_for(client: AsyncClient, admin: Account, owner: Account) -> str:
    response = await client.post(
        "/api/v1/api-keys", headers=admin.headers, json={"name": "agent", "user_id": owner.id}
    )
    key: str = response.json()["key"]
    return key


# --- The default policies, as an agent meets them

READ, WRITE, DELETE, LIST = "read_file", "write_file", "delete_file", "list_files"
ALLOW, DENY, APPROVAL = "allow", "deny", "require_approval"


@pytest.mark.parametrize(
    ("role", "tool", "path", "expected"),
    [
        ("viewer", READ, "/public/welcome.txt", ALLOW),
        ("viewer", LIST, None, ALLOW),
        ("viewer", LIST, "/public", ALLOW),
        ("viewer", WRITE, "/public/welcome.txt", DENY),
        ("viewer", DELETE, "/public/welcome.txt", DENY),
        ("developer", WRITE, "/projects/app/main.py", ALLOW),
        ("developer", WRITE, "/protected/financial-report.txt", APPROVAL),
        ("developer", DELETE, "/protected/financial-report.txt", APPROVAL),
        ("developer", DELETE, "/public/welcome.txt", APPROVAL),
        ("developer", DELETE, "/restricted/credentials.txt", DENY),
        ("developer", WRITE, "/elsewhere/file.txt", DENY),
        ("admin", READ, "/restricted/credentials.txt", DENY),
        ("admin", LIST, "/restricted", DENY),
        ("admin", DELETE, "/public/../restricted/credentials.txt", DENY),
        ("admin", DELETE, "/public/../../etc/passwd", DENY),
    ],
)
async def test_default_policies(
    client: AsyncClient, viewer: Account, role: str, tool: str, path: str | None, expected: str
) -> None:
    arguments = {} if path is None else {"directory" if tool == LIST else "path": path}
    if tool == WRITE:
        arguments["content"] = "x"
    response = await client.post(
        "/api/v1/policies/test",
        headers=viewer.headers,
        json={"role": role, "tool": tool, "arguments": arguments},
    )
    assert response.status_code == 200
    assert response.json()["effect"] == expected
    assert response.json()["reason"]


@pytest.mark.parametrize("role", list(Role))
async def test_refused_calls_change_nothing(
    app: FastAPI,
    client: AsyncClient,
    admin: Account,
    make_account: AccountFactory,
    files: VirtualFilesystem,
    sandbox: RecordingTransport,
    role: Role,
) -> None:
    """Denied calls, and calls awaiting an approval that does not exist yet, never run."""
    owner = await make_account(role, f"agent-{role}@example.com")
    async with connect(app, await key_for(client, admin, owner)) as agent:
        denied = await agent.call_tool(DELETE, {"path": "/restricted/credentials.txt"})
        sensitive = await agent.call_tool(DELETE, {"path": "/protected/financial-report.txt"})
        secret = await agent.call_tool(
            WRITE, {"path": "/projects/k", "content": "-----begin rsa private key-----"}
        )
    assert denied.is_error
    assert "Block the restricted area" in text_of(denied)
    assert sensitive.is_error
    assert ("needs human approval" in text_of(sensitive)) is (role is not Role.VIEWER)
    assert secret.is_error
    assert "Block writing private keys" in text_of(secret)
    assert sandbox.tool_calls() == 0
    assert {path: files.read(path) for path in INITIAL_FILES} == INITIAL_FILES


async def test_the_path_that_was_judged_is_the_path_forwarded(
    app: FastAPI, client: AsyncClient, admin: Account, sandbox: RecordingTransport
) -> None:
    async with connect(app, await key_for(client, admin, admin)) as agent:
        result = await agent.call_tool(READ, {"path": "/restricted/..//public/./welcome.txt"})
        await agent.call_tool(LIST, {})
    assert not result.is_error
    calls = [r.content.decode() for r in sandbox.requests if b'"tools/call"' in r.content]
    assert '"/public/welcome.txt"' in calls[0]
    assert "restricted" not in calls[0]
    assert '"directory":"/"' in calls[1].replace(" ", "")


# --- The management API


async def test_policy_changes_apply_to_the_next_call(
    app: FastAPI, client: AsyncClient, admin: Account, developer: Account
) -> None:
    async with connect(app, await key_for(client, admin, developer)) as agent:
        assert not (await agent.call_tool(READ, NOTE)).is_error

        created = await client.post("/api/v1/policies", headers=admin.headers, json=POLICY)
        assert created.status_code == 201
        refused = await agent.call_tool(READ, NOTE)
        assert "Notes are private. (policy: Hide notes)" in text_of(refused)

        path = f"/api/v1/policies/{created.json()['id']}"
        disabled = await client.put(path, headers=admin.headers, json=POLICY | {"enabled": False})
        assert disabled.json()["enabled"] is False
        assert not (await agent.call_tool(READ, NOTE)).is_error

        await client.put(path, headers=admin.headers, json=POLICY)
        assert (await agent.call_tool(READ, NOTE)).is_error
        assert (await client.delete(path, headers=admin.headers)).status_code == 204
        assert not (await agent.call_tool(READ, NOTE)).is_error


async def test_policy_round_trips_through_the_database(client: AsyncClient, admin: Account) -> None:
    created = (await client.post("/api/v1/policies", headers=admin.headers, json=POLICY)).json()
    listed = (await client.get("/api/v1/policies", headers=admin.headers)).json()
    assert created in listed
    assert {key: created[key] for key in POLICY} == POLICY


@pytest.mark.parametrize("role", [Role.DEVELOPER, Role.VIEWER])
async def test_only_admins_change_policies(
    client: AsyncClient, make_account: AccountFactory, role: Role
) -> None:
    account = await make_account(role)
    listed = await client.get("/api/v1/policies", headers=account.headers)
    assert listed.status_code == 200
    path = f"/api/v1/policies/{listed.json()[0]['id']}"
    statuses = [
        (await client.post("/api/v1/policies", headers=account.headers, json=POLICY)).status_code,
        (await client.put(path, headers=account.headers, json=POLICY)).status_code,
        (await client.delete(path, headers=account.headers)).status_code,
    ]
    assert statuses == [403, 403, 403]
    assert (await client.get("/api/v1/policies", headers=account.headers)).json() == listed.json()


async def test_agents_and_strangers_cannot_use_the_policy_api(
    client: AsyncClient, admin: Account
) -> None:
    key = await key_for(client, admin, admin)
    for headers in ({}, {"Authorization": f"Bearer {key}"}):
        assert (await client.get("/api/v1/policies", headers=headers)).status_code == 401
        response = await client.post("/api/v1/policies", headers=headers, json=POLICY)
        assert response.status_code == 401
        response = await client.post(
            "/api/v1/policies/test", headers=headers, json={"role": "admin", "tool": READ}
        )
        assert response.status_code == 401


async def test_bad_requests(client: AsyncClient, admin: Account) -> None:
    missing = "/api/v1/policies/00000000-0000-0000-0000-000000000000"
    headers = admin.headers
    assert (await client.put(missing, headers=headers, json=POLICY)).status_code == 404
    assert (await client.delete(missing, headers=headers)).status_code == 404
    invalid = POLICY | {"paths": ["/public/../x"]}
    response = await client.post("/api/v1/policies", headers=headers, json=invalid)
    assert response.status_code == 422
    assert "write this path as /x" in response.text
    assert (await client.post("/api/v1/policies", headers=headers, json=POLICY)).status_code == 201
    assert (await client.post("/api/v1/policies", headers=headers, json=POLICY)).status_code == 409


async def test_trying_a_call_does_not_run_it(
    client: AsyncClient, viewer: Account, sandbox: RecordingTransport
) -> None:
    response = await client.post(
        "/api/v1/policies/test",
        headers=viewer.headers,
        json={
            "role": "developer",
            "tool": WRITE,
            "arguments": {"path": "/public/x", "content": ""},
        },
    )
    assert response.json() == {
        "effect": "allow",
        "reason": "Developers and administrators may create and edit working files.",
        "policy": "Write working files",
    }
    assert sandbox.tool_calls() == 0


async def test_an_unreadable_policy_blocks_calls(
    app: FastAPI,
    client: AsyncClient,
    admin: Account,
    db: AsyncSession,
    sandbox: RecordingTransport,
) -> None:
    """Skipping a policy that cannot be understood could silently remove a restriction."""
    await db.execute(
        update(Policy).where(Policy.name == "Block the restricted area").values(paths=["oops"])
    )
    await db.commit()
    async with connect(app, await key_for(client, admin, admin)) as agent:
        result = await agent.call_tool(READ, {"path": "/public/welcome.txt"})
    assert result.is_error
    assert "could not be evaluated" in text_of(result)
    assert sandbox.tool_calls() == 0
