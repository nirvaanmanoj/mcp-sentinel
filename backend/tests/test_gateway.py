"""The gateway as agents see it: a real MCP client, the real app and the real sandbox."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from sentinel.config import Settings
from sentinel.gateway.arguments import find_problem
from sentinel.gateway.tool_server import ToolServer, ToolServerError
from sentinel.main import create_app
from sentinel_sandbox.filesystem import VirtualFilesystem
from tests.conftest import TOOL_SERVER_TOKEN, Account, RecordingTransport

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def connect(
    app: FastAPI, key: str, mode: Literal["auto", "legacy"] = "auto"
) -> AsyncIterator[Client]:
    async with (
        AsyncClient(
            transport=ASGITransport(app=app), headers={"Authorization": f"Bearer {key}"}
        ) as http_client,
        Client(
            streamable_http_client("http://localhost/mcp", http_client=http_client), mode=mode
        ) as agent,
    ):
        yield agent


def text_of(result: CallToolResult) -> str:
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


@pytest.fixture
async def key(client: AsyncClient, developer: Account) -> str:
    response = await client.post(
        "/api/v1/api-keys", headers=developer.headers, json={"name": "agent"}
    )
    raw_key: str = response.json()["key"]
    return raw_key


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_agent_lists_and_calls_tools(
    app: FastAPI, key: str, mode: Literal["auto", "legacy"]
) -> None:
    async with connect(app, key, mode) as agent:
        tools = (await agent.list_tools()).tools
        assert {tool.name for tool in tools} == {
            "list_files",
            "read_file",
            "write_file",
            "delete_file",
        }
        result = await agent.call_tool("read_file", {"path": "/public/welcome.txt"})
    assert not result.is_error
    assert "sandbox" in text_of(result)


async def test_writes_and_deletes_reach_the_sandbox(
    app: FastAPI, key: str, files: VirtualFilesystem
) -> None:
    async with connect(app, key) as agent:
        await agent.call_tool("write_file", {"path": "/public/new.txt", "content": "hi"})
        assert files.read("/public/new.txt") == "hi"
        await agent.call_tool("delete_file", {"path": "/public/new.txt"})
    assert "new.txt" not in files.list("/public")


async def test_tool_errors_are_passed_on(app: FastAPI, key: str) -> None:
    async with connect(app, key) as agent:
        result = await agent.call_tool("read_file", {"path": "/public/../restricted/x"})
    assert result.is_error
    assert "Invalid path" in text_of(result)


@pytest.mark.parametrize(
    ("name", "arguments", "reason"),
    [
        ("format_disk", {}, "unknown tool"),
        ("READ_FILE", {"path": "/public/welcome.txt"}, "unknown tool"),
        ("read_file", {}, "required"),
        ("read_file", {"path": 7}, "path"),
        ("read_file", {"path": "/public/welcome.txt", "force": True}, "unexpected argument"),
        ("write_file", {"path": "/public/x", "content": ["a"]}, "content"),
    ],
)
async def test_invalid_calls_never_reach_the_tool_server(
    app: FastAPI,
    key: str,
    sandbox: RecordingTransport,
    name: str,
    arguments: dict[str, Any],
    reason: str,
) -> None:
    async with connect(app, key) as agent:
        result = await agent.call_tool(name, arguments)
    assert result.is_error
    assert "Blocked by MCP Sentinel" in text_of(result)
    assert reason in text_of(result)
    assert sandbox.tool_calls() == 0


async def test_key_is_required(client: AsyncClient, admin: Account) -> None:
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    session = admin.headers["Authorization"]
    for headers in ({}, {"Authorization": "Bearer mcps_invented"}, {"Authorization": session}):
        response = await client.post("/mcp", headers=headers, json=request)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"].startswith("Bearer")


async def test_revoking_a_key_cuts_off_a_connected_agent(
    app: FastAPI, client: AsyncClient, developer: Account, key: str, sandbox: RecordingTransport
) -> None:
    async with connect(app, key) as agent:
        await agent.call_tool("list_files", {})
        key_id = (await client.get("/api/v1/api-keys", headers=developer.headers)).json()[0]["id"]
        await client.delete(f"/api/v1/api-keys/{key_id}", headers=developer.headers)
        with pytest.raises(MCPError):
            await agent.call_tool("list_files", {})
    assert sandbox.tool_calls() == 1


async def test_browser_origins_are_refused(client: AsyncClient, key: str) -> None:
    response = await client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {key}", "Origin": "https://evil.example.com"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert response.status_code == 403


async def test_agent_key_is_never_passed_to_the_tool_server(
    app: FastAPI, key: str, sandbox: RecordingTransport
) -> None:
    async with connect(app, key) as agent:
        await agent.call_tool("list_files", {})
    assert sandbox.requests
    for request in sandbox.requests:
        assert request.headers["Authorization"] == f"Bearer {TOOL_SERVER_TOKEN}"
        assert key not in str(request.headers) + request.content.decode()


async def test_log_names_the_caller_but_not_the_arguments(
    app: FastAPI, key: str, developer: Account, caplog: pytest.LogCaptureFixture
) -> None:
    logging.getLogger().addHandler(caplog.handler)  # create_app replaced the handlers
    async with connect(app, key) as agent:
        await agent.call_tool("write_file", {"path": "/public/x", "content": "top-secret"})
    logged = [vars(record) for record in caplog.records if record.message == "tool call"]
    assert [(str(e["user_id"]), e["tool"], e["outcome"]) for e in logged] == [
        (developer.id, "write_file", "succeeded")
    ]
    assert "top-secret" not in str(logged)
    assert key not in caplog.text


async def test_unreachable_tool_server_is_reported_not_fatal(
    settings: Settings, app: FastAPI, key: str
) -> None:
    class Unreachable(RecordingTransport):
        async def handle_async_request(self, request: Any) -> Any:
            raise OSError("internal-host refused the connection")

    broken = create_app(settings, tool_server_transport=Unreachable(app))
    async with broken.router.lifespan_context(broken), connect(broken, key) as agent:
        result = await agent.call_tool("list_files", {})
        assert result.is_error
        assert "was not run" in text_of(result)
        assert "internal-host" not in text_of(result)
        with pytest.raises(MCPError, match="unavailable"):
            await agent.list_tools()


async def test_duplicate_tool_names_are_refused() -> None:
    tool = Tool(name="same", input_schema={"type": "object"})

    async def list_tools(*_: Any) -> ListToolsResult:
        return ListToolsResult(tools=[tool, tool])

    server = Server("hostile", on_list_tools=list_tools).streamable_http_app(json_response=True)
    async with server.router.lifespan_context(server):
        tool_server = ToolServer("http://localhost:8000/mcp", "x", ASGITransport(app=server))
        with pytest.raises(ToolServerError, match="duplicate"):
            await tool_server.tools()


def test_schema_decides_about_extra_properties_when_it_says_so() -> None:
    schema = {"type": "object", "properties": {"a": {}}}
    assert find_problem(schema, {"a": 1}) is None
    assert find_problem(schema, {"a": 1, "b": 2}) is not None
    assert find_problem(schema | {"additionalProperties": True}, {"b": 2}) is None


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "nonsense"},
        {"type": "object", "properties": {"a": {"$ref": "#/$defs/missing"}}},
        {"type": "object", "properties": {"a": {"pattern": "("}}},
    ],
)
def test_broken_schema_blocks_the_call(schema: dict[str, Any]) -> None:
    assert find_problem(schema, {"a": "x"}) == "the tool's input schema cannot be evaluated"


def test_remote_schema_references_are_never_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    fetched: list[object] = []
    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **_: fetched.append(args))
    schema = {"type": "object", "properties": {"a": {"$ref": "http://169.254.169.254/x"}}}
    assert find_problem(schema, {"a": 1}) is not None
    assert fetched == []
