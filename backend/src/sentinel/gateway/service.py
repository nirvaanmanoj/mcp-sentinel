"""What happens to each tool call."""

import logging
import time
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from mcp.types import CallToolResult, TextContent, Tool

from sentinel.auth.service import AgentIdentity
from sentinel.gateway.arguments import find_problem
from sentinel.gateway.tool_server import ToolServer, ToolServerError

logger = logging.getLogger(__name__)

_MAX_LOGGED_NAME = 128


class Outcome(StrEnum):
    BLOCKED = "blocked"
    SUCCEEDED = "succeeded"
    TOOL_ERROR = "tool_error"  # the tool ran and reported a failure
    UNAVAILABLE = "unavailable"  # no usable answer; the tool may or may not have run


class GatewayService:
    def __init__(self, tool_server: ToolServer) -> None:
        self._tool_server = tool_server

    async def list_tools(self) -> Mapping[str, Tool]:
        return await self._tool_server.tools()

    async def call_tool(
        self, agent: AgentIdentity, name: str, arguments: dict[str, Any]
    ) -> CallToolResult:
        """Check a call and forward it only if every check passes."""
        started = time.perf_counter()
        outcome, result = await self._process(name, arguments)
        # Argument values stay out of the log, since they can hold sensitive content.
        logger.info(
            "tool call",
            extra={
                "tool": name[:_MAX_LOGGED_NAME],
                "outcome": outcome,
                "user_id": agent.user_id,
                "api_key_id": agent.api_key_id,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return result

    async def _process(
        self, name: str, arguments: dict[str, Any]
    ) -> tuple[Outcome, CallToolResult]:
        try:
            tool = (await self._tool_server.tools()).get(name)
        except ToolServerError:
            logger.exception("could not list tools")
            return Outcome.UNAVAILABLE, _error(
                "The tool server is unavailable. The tool was not run."
            )
        if tool is None:
            return Outcome.BLOCKED, _error("Blocked by MCP Sentinel: unknown tool.")
        if problem := find_problem(tool.input_schema, arguments):
            return Outcome.BLOCKED, _error(f"Blocked by MCP Sentinel: invalid arguments: {problem}")

        try:
            result = await self._tool_server.call(name, arguments)
        except ToolServerError:
            logger.exception("tool call failed")
            return Outcome.UNAVAILABLE, _error(
                "The tool server did not give a usable answer. The tool may or may not have run."
            )
        return (Outcome.TOOL_ERROR if result.is_error else Outcome.SUCCEEDED), result


def _error(message: str) -> CallToolResult:
    """A refusal the agent's model can read, unlike a protocol error."""
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)
