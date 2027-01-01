"""Human approval, from the agent's call to the outcome."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import anyio
import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient, Response
from mcp.types import CallToolResult
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.approvals.store import MAX_PENDING_PER_KEY
from sentinel.db.models import ApiKey, ApprovalRequest, Policy
from sentinel_sandbox.filesystem import FileError, VirtualFilesystem
from tests.conftest import Account, RecordingTransport
from tests.test_gateway import connect, text_of

pytestmark = pytest.mark.anyio

REPORT = "/protected/financial-report.txt"
ID_META = "mcp-sentinel/approval-request-id"


@dataclass
class Agent:
    """A developer's agent, which reconnects for every call."""

    app: FastAPI
    key: str

    async def call(self, tool: str, **arguments: Any) -> CallToolResult:
        async with connect(self.app, self.key) as client:
            return await client.call_tool(tool, arguments)

    async def hold(self, tool: str = "delete_file", **arguments: Any) -> str:
        """Make a call that needs approval, and return the request's ID."""
        result = await self.call(tool, **(arguments or {"path": REPORT}))
        assert result.is_error
        assert "NOT RUN YET" in text_of(result)
        assert result.meta is not None
        request_id: str = result.meta[ID_META]
        return request_id

    async def check(self, request_id: str) -> CallToolResult:
        return await self.call("sentinel_check_approval", request_id=request_id)


@dataclass
class Approver:
    client: AsyncClient
    account: Account

    async def decide(self, request_id: str, decision: str, **body: Any) -> Response:
        return await self.client.post(
            f"/api/v1/approvals/{request_id}/{decision}", headers=self.account.headers, json=body
        )

    async def status(self, request_id: str) -> str:
        response = await self.client.get(
            f"/api/v1/approvals/{request_id}", headers=self.account.headers
        )
        status: str = response.json()["status"]
        return status


async def make_agent(app: FastAPI, client: AsyncClient, owner: Account) -> Agent:
    response = await client.post("/api/v1/api-keys", headers=owner.headers, json={"name": "agent"})
    return Agent(app, response.json()["key"])


@pytest.fixture
async def agent(app: FastAPI, client: AsyncClient, developer: Account) -> Agent:
    return await make_agent(app, client, developer)


@pytest.fixture
def approver(client: AsyncClient, admin: Account) -> Approver:
    return Approver(client, admin)


def exists(files: VirtualFilesystem, path: str = REPORT) -> bool:
    try:
        files.read(path)
    except FileError:
        return False
    return True


# --- The demonstration scenarios


async def test_scenario_3_sensitive_call_waits(
    agent: Agent, approver: Approver, files: VirtualFilesystem, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    listed = await approver.client.get(
        "/api/v1/approvals", headers=approver.account.headers, params={"status": "pending"}
    )
    (shown,) = listed.json()
    assert shown["id"] == request_id
    assert shown["requested_by"] == "developer@example.com"
    assert shown["tool"] == "delete_file"
    assert shown["arguments"] == {"path": REPORT}
    assert shown["arguments_text"] == f'{{\n  "path": "{REPORT}"\n}}'
    assert shown["policy"] == "Approve deletions"
    assert "Still waiting" in text_of(await agent.check(request_id))
    assert exists(files)
    assert sandbox.tool_calls() == 0


async def test_scenario_4_rejected_call_never_runs(
    agent: Agent, approver: Approver, files: VirtualFilesystem, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    rejected = await approver.decide(request_id, "reject", note="Keep this report.")
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["decided_by"] == "admin@example.com"

    assert (await approver.decide(request_id, "approve")).status_code == 409
    answer = await agent.check(request_id)
    assert answer.is_error
    assert "Rejected" in text_of(answer)
    assert "Keep this report." in text_of(answer)
    assert exists(files)
    assert sandbox.tool_calls() == 0


async def test_scenario_5_approved_call_runs_once(
    agent: Agent, approver: Approver, files: VirtualFilesystem, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    approved = await approver.decide(request_id, "approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "succeeded"
    assert approved.json()["decided_by"] == "admin@example.com"
    assert approved.json()["finished_at"]
    assert REPORT in approved.json()["result"]["content"][0]["text"]
    assert not exists(files)

    async with connect(agent.app, agent.key) as client:
        answer = await client.call_tool("sentinel_check_approval", {"request_id": request_id})
    assert not answer.is_error
    assert "Approved and run" in text_of(answer)

    # Neither a second approval nor a late rejection changes anything.
    for decision in ("approve", "reject"):
        assert (await approver.decide(request_id, decision)).status_code == 409
    assert await approver.status(request_id) == "succeeded"
    assert sandbox.tool_calls() == 1


# --- Running at most once


async def test_simultaneous_approvals_run_the_call_once(
    agent: Agent, approver: Approver, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    sandbox.delay = 0.1
    statuses: list[int] = []

    async def decide(decision: str) -> None:
        statuses.append((await approver.decide(request_id, decision)).status_code)

    async with anyio.create_task_group() as group:
        for _ in range(4):
            group.start_soon(decide, "approve")
    assert sorted(statuses) == [200, 409, 409, 409]
    assert sandbox.tool_calls() == 1


async def test_call_is_claimed_before_it_runs(
    agent: Agent, approver: Approver, sandbox: RecordingTransport
) -> None:
    """If the server stopped in the middle, the request must already be unusable."""
    request_id = await agent.hold()
    seen: list[str] = []
    original = sandbox.handle_async_request

    async def spy(request: Any) -> Any:
        if b'"tools/call"' in request.content:
            seen.append(await approver.status(request_id))
        return await original(request)

    sandbox.handle_async_request = spy  # type: ignore[method-assign]
    await approver.decide(request_id, "approve")
    assert seen == ["executing"]


async def test_interrupted_execution_is_unknown_and_never_repeated(
    agent: Agent, approver: Approver, db: AsyncSession, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    await db.execute(
        update(ApprovalRequest).values(
            status="executing", decided_at=func.now() - timedelta(minutes=5)
        )
    )
    await db.commit()
    assert await approver.status(request_id) == "unknown"
    assert "may or may not have run" in text_of(await agent.check(request_id))
    assert (await approver.decide(request_id, "approve")).status_code == 409
    assert sandbox.tool_calls() == 0


async def test_lost_answer_is_unknown_and_never_repeated(
    agent: Agent, approver: Approver, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    sandbox.down = True  # the tool list is still cached, so only the call itself fails
    assert (await approver.decide(request_id, "approve")).json()["status"] == "unknown"
    sandbox.down = False
    assert (await approver.decide(request_id, "approve")).status_code == 409
    assert sandbox.tool_calls() == 0


# --- Time passes, things change


async def test_expired_request_cannot_be_decided(
    agent: Agent, approver: Approver, db: AsyncSession, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    await db.execute(update(ApprovalRequest).values(expires_at=func.now()))
    await db.commit()
    for decision in ("approve", "reject"):
        assert (await approver.decide(request_id, decision)).status_code == 409
    assert await approver.status(request_id) == "expired"
    assert "Nobody decided in time" in text_of(await agent.check(request_id))
    assert sandbox.tool_calls() == 0
    # Asking again opens a fresh request rather than returning the dead one.
    assert await agent.hold() != request_id


async def test_requests_last_as_long_as_configured(agent: Agent, db: AsyncSession) -> None:
    await agent.hold()
    request = (await db.scalars(select(ApprovalRequest))).one()
    assert request.expires_at - request.created_at == timedelta(minutes=60)


@pytest.mark.parametrize("change", ["key revoked", "user deactivated", "role lowered", "denied"])
async def test_approval_does_not_override_later_restrictions(
    agent: Agent,
    approver: Approver,
    developer: Account,
    db: AsyncSession,
    sandbox: RecordingTransport,
    change: str,
) -> None:
    request_id = await agent.hold()
    user_path, headers = f"/api/v1/users/{developer.id}", approver.account.headers
    if change == "key revoked":
        await db.execute(update(ApiKey).values(revoked_at=func.now()))
    elif change == "user deactivated":
        await approver.client.patch(user_path, headers=headers, json={"is_active": False})
    elif change == "role lowered":
        await approver.client.patch(user_path, headers=headers, json={"role": "viewer"})
    else:
        await db.execute(
            update(Policy).where(Policy.name == "Approve deletions").values(effect="deny")
        )
    await db.commit()

    response = await approver.decide(request_id, "approve")
    assert response.status_code == 200
    assert response.json()["status"] == "blocked"
    assert response.json()["note"]
    assert (await approver.decide(request_id, "approve")).status_code == 409
    assert sandbox.tool_calls() == 0


async def test_call_that_no_longer_means_the_same_is_blocked(
    agent: Agent, approver: Approver, db: AsyncSession, sandbox: RecordingTransport
) -> None:
    await db.execute(
        update(Policy).where(Policy.name == "Read shared files").values(effect="require_approval")
    )
    await db.commit()
    request_id = await agent.hold("list_files", directory="/public")
    # As if the approver had seen a version of the tool without this argument.
    await db.execute(update(ApprovalRequest).values(arguments={}))
    await db.commit()
    response = await approver.decide(request_id, "approve")
    assert response.json()["status"] == "blocked"
    assert "changed" in response.json()["note"]
    assert sandbox.tool_calls() == 0


async def test_unreachable_tool_server_leaves_the_request_waiting(
    app: FastAPI, agent: Agent, approver: Approver, sandbox: RecordingTransport
) -> None:
    request_id = await agent.hold()
    sandbox.down = True
    app.state.gateway_service._tool_server._tools_expire_at = 0  # so the call cannot be checked
    assert (await approver.decide(request_id, "approve")).status_code == 503
    assert await approver.status(request_id) == "pending"
    sandbox.down = False
    assert (await approver.decide(request_id, "approve")).json()["status"] == "succeeded"


async def test_tool_failure_is_recorded(
    agent: Agent, approver: Approver, files: VirtualFilesystem
) -> None:
    request_id = await agent.hold()
    files.delete(REPORT)
    assert (await approver.decide(request_id, "approve")).json()["status"] == "tool_error"
    answer = await agent.check(request_id)
    assert answer.is_error


# --- Who may see and decide


async def test_only_administrators_decide(
    agent: Agent, approver: Approver, developer: Account, viewer: Account, client: AsyncClient
) -> None:
    request_id = await agent.hold()
    agents_key = Account("", "", {"Authorization": f"Bearer {agent.key}"})
    for account, expected in ((developer, 403), (viewer, 403), (agents_key, 401)):
        for decision in ("approve", "reject"):
            response = await Approver(client, account).decide(request_id, decision)
            assert response.status_code == expected
    assert await approver.status(request_id) == "pending"


async def test_others_see_only_their_own_requests(
    app: FastAPI, agent: Agent, admin: Account, developer: Account, client: AsyncClient
) -> None:
    own = await agent.hold()
    admins_agent = await make_agent(app, client, admin)
    other = await admins_agent.hold()

    listed = await client.get("/api/v1/approvals", headers=developer.headers)
    assert [request["id"] for request in listed.json()] == [own]
    for request_id, expected in ((own, 200), (other, 404)):
        path = f"/api/v1/approvals/{request_id}"
        assert (await client.get(path, headers=developer.headers)).status_code == expected
    everything = await client.get("/api/v1/approvals", headers=admin.headers)
    assert len(everything.json()) == 2

    # The same separation applies between agents.
    assert "no approval request" in text_of(await agent.check(other))
    assert "no approval request" in text_of(await agent.check("nonsense"))


# --- The queue


async def test_repeating_a_waiting_call_returns_the_same_request(
    agent: Agent, db: AsyncSession
) -> None:
    assert await agent.hold() == await agent.hold()
    assert await db.scalar(select(func.count()).select_from(ApprovalRequest)) == 1


async def test_parallel_retries_share_one_request(agent: Agent, db: AsyncSession) -> None:
    await agent.call("list_files")  # records the key's use, which would otherwise wait below
    # Stand in for a first attempt that has not committed yet. The retry must wait to see it.
    key = (await db.scalars(select(ApiKey).with_for_update())).one()
    first = ApprovalRequest(
        user_id=key.user_id,
        api_key_id=key.id,
        tool="delete_file",
        arguments={"path": REPORT},
        reason="first",
        status="pending",
        expires_at=func.now() + timedelta(hours=1),
    )
    db.add(first)
    await db.flush()
    ids: list[str] = []

    async def retry() -> None:
        ids.append(await agent.hold())

    async with anyio.create_task_group() as group:
        group.start_soon(retry)
        await anyio.sleep(0.3)
        await db.commit()
    assert ids == [str(first.id)]


async def test_queue_is_limited_per_agent(agent: Agent, db: AsyncSession) -> None:
    async with connect(agent.app, agent.key) as client:
        for number in range(MAX_PENDING_PER_KEY):
            await client.call_tool("delete_file", {"path": f"/public/{number}"})
        refused = await client.call_tool("delete_file", {"path": "/public/one-more"})
    assert "Too many" in text_of(refused)
    count = await db.scalar(select(func.count()).select_from(ApprovalRequest))
    assert count == MAX_PENDING_PER_KEY


async def test_unusual_characters_survive_waiting(
    agent: Agent, approver: Approver, files: VirtualFilesystem
) -> None:
    content = 'nul \x00, quote ", emoji 🔒'
    request_id = await agent.hold("write_file", path="/protected/new.txt", content=content)
    assert (await approver.decide(request_id, "approve")).json()["status"] == "succeeded"
    assert files.read("/protected/new.txt") == content


async def test_bad_requests(approver: Approver) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    for decision in ("approve", "reject"):
        assert (await approver.decide(missing, decision)).status_code == 404
    response = await approver.client.get(
        "/api/v1/approvals", headers=approver.account.headers, params={"status": "nonsense"}
    )
    assert response.status_code == 422
