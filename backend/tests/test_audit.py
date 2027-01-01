"""The audit log: complete, unchangeable, and free of secrets."""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from mcp import MCPError
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.audit.redaction import clean_text, redact_arguments
from sentinel.db.models import AuditEvent, AuditOutcome, Policy
from sentinel_sandbox.filesystem import VirtualFilesystem
from tests.conftest import PASSWORD, Account, RecordingTransport
from tests.test_approvals import REPORT, Agent, Approver, make_agent
from tests.test_gateway import connect

pytestmark = pytest.mark.anyio

SECRET = "hunter2-top-secret"


async def events(client: AsyncClient, account: Account, **filters: Any) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/audit/events", headers=account.headers, params=filters)
    assert response.status_code == 200, response.text
    found: list[dict[str, Any]] = response.json()["events"]
    return found


@pytest.fixture
async def agent(app: FastAPI, client: AsyncClient, developer: Account) -> Agent:
    return await make_agent(app, client, developer)


# --- Every call leaves a trace


async def test_allowed_call(client: AsyncClient, admin: Account, agent: Agent) -> None:
    await agent.call("read_file", path="/public/./welcome.txt")
    (event,) = await events(client, admin, action="tool.call")
    assert event["actor"] == "developer@example.com"
    assert event["api_key_name"] == "agent"
    assert event["tool"] == "read_file"
    assert event["resource"] == "/public/welcome.txt"
    assert event["decision"] == "allow"
    assert event["policy"] == "Read shared files"
    assert event["reason"]
    assert event["execution"] == "succeeded"
    assert event["duration_ms"] >= 0
    assert event["error"] is None
    assert len(event["request_id"]) == 32


@pytest.mark.parametrize(
    ("tool", "arguments", "reason"),
    [
        ("read_file", {"path": "/restricted/credentials.txt"}, "restricted area"),
        ("read_file", {"path": "/elsewhere"}, "No policy allows"),
        ("read_file", {"path": "/../x"}, "above the root"),
        ("read_file", {"path": 7}, "Invalid arguments"),
        ("format_disk", {}, "Unknown tool"),
        ("x" * 5000, {}, "Unknown tool"),
        ("nul\x00\ud83d", {"\x00": "\x00"}, "Unknown tool"),
    ],
)
async def test_refused_call(
    client: AsyncClient, admin: Account, agent: Agent, tool: str, arguments: Any, reason: str
) -> None:
    if "\ud83d" in tool:
        tool = tool.replace("\ud83d", "")  # half an emoji cannot be sent as UTF-8
    await agent.call(tool, **arguments)
    (event,) = await events(client, admin, action="tool.call")
    assert event["decision"] == "deny"
    assert reason in event["reason"]
    assert event["execution"] == "not_run"


async def test_failures_are_recorded(
    app: FastAPI,
    client: AsyncClient,
    admin: Account,
    agent: Agent,
    db: AsyncSession,
    sandbox: RecordingTransport,
) -> None:
    await agent.call("read_file", path="/public/missing.txt")
    sandbox.down = True  # the tool list is cached, so the call is attempted
    await agent.call("read_file", path="/public/welcome.txt")
    app.state.gateway_service._tool_server._tools_expire_at = 0
    await agent.call("read_file", path="/public/welcome.txt")
    sandbox.down = False
    await db.execute(update(Policy).values(paths=["oops"]))
    await db.commit()
    await agent.call("read_file", path="/public/welcome.txt")

    found = await events(client, admin, action="tool.call")
    assert [(event["decision"], event["execution"]) for event in reversed(found)] == [
        ("allow", "tool_error"),
        ("allow", "unknown"),
        ("deny", "not_run"),
        ("deny", "not_run"),
    ]
    assert found[3]["error"] == "The tool reported a failure."
    assert found[2]["error"] == "The tool server gave no usable answer."
    assert "unavailable" in found[1]["reason"]
    assert "could not be evaluated" in found[0]["reason"]


async def test_no_record_means_no_call(
    agent: Agent,
    db: AsyncSession,
    sandbox: RecordingTransport,
    files: VirtualFilesystem,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await agent.call("list_files")
    before = sandbox.tool_calls()
    await db.execute(text("ALTER TABLE audit_events RENAME TO audit_events_away"))
    await db.commit()
    try:
        async with connect(agent.app, agent.key) as connection:
            for tool, arguments in (
                ("write_file", {"path": "/public/new.txt", "content": SECRET}),
                ("write_file", {"path": REPORT, "content": SECRET}),  # needs approval
            ):
                with pytest.raises(MCPError) as caught:
                    await connection.call_tool(tool, arguments)
                assert "audit_events" not in str(caught.value)  # no internals for the agent
    finally:
        await db.execute(text("ALTER TABLE audit_events_away RENAME TO audit_events"))
        await db.commit()
    assert sandbox.tool_calls() == before
    assert "new.txt" not in str(files.list("/public"))
    assert "audit_events" in caplog.text  # operators do see why
    assert SECRET not in caplog.text
    # Nor may a request reach the queue untraced.
    assert await db.scalar(text("SELECT count(*) FROM approval_requests")) == 0


async def test_event_is_saved_before_the_tool_runs(
    agent: Agent, db: AsyncSession, sandbox: RecordingTransport
) -> None:
    seen: list[int | None] = []
    original = sandbox.handle_async_request

    async def spy(request: Any) -> Any:
        if b'"tools/call"' in request.content:
            query = select(func.count()).where(AuditEvent.action == "tool.call")
            seen.append(await db.scalar(query))
        return await original(request)

    sandbox.handle_async_request = spy  # type: ignore[method-assign]
    await agent.call("list_files")
    assert seen == [1]


async def test_lost_outcome_becomes_unknown(
    client: AsyncClient, admin: Account, db: AsyncSession
) -> None:
    for minutes in (0, 5):
        db.add(
            AuditEvent(
                actor="a",
                action="tool.call",
                decision="allow",
                details={},
                occurred_at=func.now() - text(f"interval '{minutes} minutes'"),
            )
        )
    await db.commit()
    found = await events(client, admin, action="tool.call")
    assert {event["execution"] for event in found} == {"running", "unknown"}
    assert len(await events(client, admin, execution="unknown")) == 1


# --- Approvals


async def test_approval_history_reads_from_start_to_finish(
    client: AsyncClient, admin: Account, developer: Account, agent: Agent
) -> None:
    approver = Approver(client, admin)
    approved, rejected = await agent.hold(), await agent.hold(path="/public/welcome.txt")
    await approver.decide(approved, "approve")
    await approver.decide(approved, "approve")  # refused, so it leaves no event
    await approver.decide(rejected, "reject", note="Keep it.")

    # The requester can follow it too, including what the administrator did.
    for account in (admin, developer):
        call, decision = reversed(await events(client, account, approval_id=approved))
        assert (call["action"], call["decision"]) == ("tool.call", "require_approval")
        assert (call["actor"], call["execution"]) == (developer.email, "not_run")
        assert (decision["action"], decision["actor"]) == ("approval.approved", admin.email)
        assert decision["execution"] == "succeeded"
        assert decision["resource"] == REPORT
    _, decision = reversed(await events(client, admin, approval_id=rejected))
    assert decision["action"] == "approval.rejected"
    assert decision["execution"] == "not_run"
    assert decision["details"] == {"note": "Keep it."}


async def test_blocked_approval_is_recorded(
    client: AsyncClient, admin: Account, agent: Agent, db: AsyncSession
) -> None:
    request_id = await agent.hold()
    await db.execute(update(Policy).where(Policy.name == "Approve deletions").values(effect="deny"))
    await db.commit()
    await Approver(client, admin).decide(request_id, "approve")
    (event,) = await events(client, admin, action="approval.blocked")
    assert event["execution"] == "not_run"
    assert "Now denied" in event["details"]["note"]


# --- Changes by administrators


async def test_administrative_changes_are_recorded(
    client: AsyncClient, admin: Account, developer: Account
) -> None:
    headers = admin.headers
    new_user = {
        "email": "new@example.com",
        "display_name": "New",
        "password": PASSWORD,
        "role": "viewer",
    }
    await client.post("/api/v1/users", headers=headers, json=new_user)
    await client.post("/api/v1/users", headers=headers, json=new_user)  # conflict: no event
    path = f"/api/v1/users/{developer.id}"
    await client.patch(path, headers=headers, json={"role": "admin", "is_active": True})
    await client.patch(path, headers=headers, json={"role": "admin"})  # no change: no event
    key = (await client.post("/api/v1/api-keys", headers=headers, json={"name": "k"})).json()
    await client.delete(f"/api/v1/api-keys/{key['id']}", headers=headers)
    policy = {
        "name": "P",
        "explanation": "E",
        "effect": "deny",
        "roles": ["viewer"],
        "tools": ["*"],
    }
    created = await client.post("/api/v1/policies", headers=headers, json=policy)
    policy_path = f"/api/v1/policies/{created.json()['id']}"
    await client.put(policy_path, headers=headers, json=policy | {"enabled": False})
    await client.delete(policy_path, headers=headers)
    await client.post(
        "/api/v1/auth/change-password",
        headers=developer.headers,
        json={"current_password": PASSWORD, "new_password": SECRET},
    )

    login = await client.post(
        "/api/v1/auth/login", json={"email": admin.email, "password": PASSWORD}
    )
    found = await events(
        client, Account("", "", {"Authorization": f"Bearer {login.json()['access_token']}"})
    )
    assert [(event["action"], event["resource"], event["actor"]) for event in found[::-1]] == [
        ("user.created", "new@example.com", admin.email),
        ("user.updated", developer.email, admin.email),
        ("api_key.created", "k", admin.email),
        ("api_key.revoked", "k", admin.email),
        ("policy.created", "P", admin.email),
        ("policy.changed", "P", admin.email),
        ("policy.deleted", "P", admin.email),
        ("user.password_changed", developer.email, developer.email),
    ]
    by_action = {event["action"]: event for event in found}
    assert by_action["user.updated"]["details"]["role"] == {"from": "developer", "to": "admin"}
    assert "is_active" not in by_action["user.updated"]["details"]
    assert by_action["policy.changed"]["details"]["enabled"] is False
    assert {event["execution"] for event in found} == {None}
    for secret in (PASSWORD, SECRET, key["key"]):
        assert secret not in json.dumps(found)


# --- Secrets stay out


async def test_argument_values_never_reach_the_database(agent: Agent, db: AsyncSession) -> None:
    calls: list[tuple[str, dict[str, Any]]] = [
        ("write_file", {"path": "/public/a", "content": SECRET}),
        ("write_file", {"path": "/public/a", "content": [SECRET]}),
        ("write_file", {"path": "/public/a", "content": "", "password": SECRET}),
        ("read_file", {"path": "/public/a", "pin": 123456}),
        ("no_such_tool", {"token": SECRET, "nested": {"a": [SECRET]}}),
    ]
    for tool, arguments in calls:
        await agent.call(tool, **arguments)
    for table in ("audit_events", "audit_outcomes"):
        stored = str((await db.execute(text(f"SELECT t::text FROM {table} t"))).all())  # noqa: S608
        assert SECRET not in stored
        assert "123456" not in stored
    details = (await db.scalars(select(AuditEvent.details).order_by(AuditEvent.id))).all()
    assert {"path": "/public/a", "content": "[text, 18 characters]"} in details


async def test_failed_writes_do_not_log_arguments(
    agent: Agent, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A held call is stored with its real arguments, so that statement must not reach the log."""
    await db.execute(
        text(
            "CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'disk full'; END $$"
        )
    )
    await db.execute(
        text(
            "CREATE TRIGGER refuse BEFORE INSERT ON approval_requests "
            "FOR EACH ROW EXECUTE FUNCTION refuse()"
        )
    )
    await db.commit()
    try:
        async with connect(agent.app, agent.key) as connection:
            with pytest.raises(MCPError):
                # Errors shorten long values, so the secret comes first to be sure it would show.
                await connection.call_tool("write_file", {"content": SECRET, "path": REPORT})
    finally:
        await db.execute(text("DROP FUNCTION refuse() CASCADE"))
        await db.commit()
    assert "disk full" in caplog.text
    assert SECRET not in caplog.text


def test_redaction_keeps_only_what_is_safe() -> None:
    arguments = {
        "path": "/a\nb",
        "count": 3,
        "force": True,
        "none": None,
        "text": "hello",
        "items": ["a", "b"],
        "object": {"a": 1},
        "api_key": 42,
        "use_token": True,
    }
    assert redact_arguments(arguments, ["path"]) == {
        "path": "/a\ufffdb",
        "count": 3,
        "force": True,
        "none": None,
        "text": "[text, 5 characters]",
        "items": "[list, 2 items]",
        "object": "[object, 1 fields]",
        "api_key": "[redacted]",
        "use_token": True,
    }
    assert len(redact_arguments({str(n): n for n in range(1000)}, [])) == 51
    assert clean_text("x" * 1000, 10) == "x" * 9 + "…"


# --- Nobody rewrites history


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET decision = 'allow'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events CASCADE",
        "UPDATE audit_outcomes SET status = 'succeeded'",
        "DELETE FROM audit_outcomes",
        "TRUNCATE audit_outcomes",
    ],
)
async def test_database_refuses_changes(agent: Agent, db: AsyncSession, statement: str) -> None:
    await agent.call("list_files")
    with pytest.raises(ProgrammingError, match="append-only"):
        await db.execute(text(statement))
    await db.rollback()
    assert await db.scalar(select(func.count()).select_from(AuditOutcome)) == 1


async def test_api_offers_no_way_to_change_events(
    client: AsyncClient, admin: Account, agent: Agent
) -> None:
    await agent.call("list_files")
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in ("/api/v1/audit/events", "/api/v1/audit/events/1"):
            response = await client.request(method, path, headers=admin.headers)
            assert response.status_code in (404, 405)


# --- Reading


async def test_visibility(
    app: FastAPI,
    client: AsyncClient,
    admin: Account,
    developer: Account,
    viewer: Account,
    agent: Agent,
) -> None:
    await agent.call("list_files")
    await (await make_agent(app, client, admin)).call("list_files")
    assert len(await events(client, admin, action="tool.call")) == 2
    assert {event["actor"] for event in await events(client, developer)} == {developer.email}
    assert await events(client, viewer) == []
    for headers in ({}, {"Authorization": f"Bearer {agent.key}"}):
        for path in ("events", "summary"):
            response = await client.get(f"/api/v1/audit/{path}", headers=headers)
            assert response.status_code == 401


async def test_filters_and_search(client: AsyncClient, admin: Account, agent: Agent) -> None:
    await agent.call("read_file", path="/public/welcome.txt")
    await agent.call("list_files", directory="/projects")
    await agent.call("read_file", path="/restricted/100%_real")

    async def tools(**filters: Any) -> list[str]:
        found = await events(client, admin, action="tool.call", **filters)
        return [event["tool"] for event in found]

    assert await tools() == ["read_file", "list_files", "read_file"]
    assert await tools(decision="deny") == ["read_file"]
    assert await tools(tool="list_files") == ["list_files"]
    assert await tools(actor="Developer@example.com", execution="succeeded") == [
        "list_files",
        "read_file",
    ]
    assert await tools(actor="admin@example.com") == []
    assert await tools(search="PROJECTS") == ["list_files"]
    assert await tools(search="100%_") == ["read_file"]
    assert await tools(search="%") == ["read_file"]  # taken literally, not as a wildcard
    assert await tools(since="2999-01-01T00:00:00Z") == []
    assert await tools(until="2999-01-01T00:00:00Z", decision="allow") == [
        "list_files",
        "read_file",
    ]


async def test_pages_cover_everything_once(
    client: AsyncClient, admin: Account, agent: Agent
) -> None:
    for _ in range(5):
        await agent.call("list_files")
    seen: list[int] = []
    params: dict[str, Any] = {"limit": 2, "action": "tool.call"}
    while True:
        response = await client.get("/api/v1/audit/events", headers=admin.headers, params=params)
        page = response.json()
        seen += [event["id"] for event in page["events"]]
        if page["next_before"] is None:
            break
        params["before"] = page["next_before"]
    assert len(seen) == 5
    assert seen == sorted(set(seen), reverse=True)


async def test_summary(client: AsyncClient, admin: Account, viewer: Account, agent: Agent) -> None:
    await agent.call("list_files")
    await agent.call("read_file", path="/public/welcome.txt")
    await agent.call("read_file", path="/restricted/x")
    await agent.hold()

    async def summary(account: Account) -> Any:
        return (await client.get("/api/v1/audit/summary", headers=account.headers)).json()

    assert await summary(admin) == {
        "hours": 24,
        "total": 4,
        "allowed": 2,
        "denied": 1,
        "held": 1,
        "pending_approvals": 1,
    }
    assert set((await summary(viewer)).values()) == {24, 0}
