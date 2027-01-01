"""Client for the tool server behind the gateway."""

import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, Tool

_TOOLS_TTL_SECONDS = 30
_OPERATION_TIMEOUT_SECONDS = 30
_MAX_PAGES = 20


class ToolServerError(Exception):
    """The tool server could not be reached, or did not give a usable answer."""


class ToolServer:
    """Opens a connection per operation.

    A shared connection would be faster, but one dropped by the network, or by a sleeping free-tier
    host, would fail every agent until it was rebuilt.
    """

    def __init__(
        self, url: str, token: str, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self._url = url
        # Sentinel's own credential. The agent's API key is never passed on.
        self._headers = {"Authorization": f"Bearer {token}"}
        self._transport = transport
        self._tools: dict[str, Tool] = {}
        self._tools_expire_at = 0.0

    async def tools(self) -> Mapping[str, Tool]:
        """The available tools by name, cached briefly."""
        if time.monotonic() >= self._tools_expire_at:
            self._tools = await self._fetch_tools()
            self._tools_expire_at = time.monotonic() + _TOOLS_TTL_SECONDS
        return self._tools

    async def call(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        """Run a tool once. Never retried: a lost answer does not mean it did not run."""
        async with self._connect() as client:
            return await client.call_tool(name, arguments)

    async def _fetch_tools(self) -> dict[str, Tool]:
        listed: list[Tool] = []
        cursor: str | None = None
        async with self._connect() as client:
            for _ in range(_MAX_PAGES):
                page = await client.list_tools(cursor=cursor)
                listed += page.tools
                cursor = page.next_cursor
                if cursor is None:
                    break
        if cursor is not None:
            raise ToolServerError("too many pages of tools")
        tools = {tool.name: tool for tool in listed}
        if len(tools) != len(listed):
            # It would be unclear which of the two schemas a call was checked against.
            raise ToolServerError("duplicate tool names")
        return tools

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[Client]:
        try:
            with anyio.fail_after(_OPERATION_TIMEOUT_SECONDS):
                async with (
                    httpx2.AsyncClient(
                        headers=self._headers,
                        timeout=_OPERATION_TIMEOUT_SECONDS,
                        transport=self._transport,
                    ) as http_client,
                    Client(
                        streamable_http_client(self._url, http_client=http_client),
                        cache=None,
                        # The agent's own client checks results against the output schema.
                        validate_tool_results=False,
                    ) as client,
                ):
                    yield client
        # The SDK raises protocol, network and grouped errors here. All mean the same to us.
        except Exception as error:
            raise ToolServerError(str(error) or type(error).__name__) from error
