"""What happens to each tool call."""

import logging
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from mcp.types import CallToolResult, TextContent, Tool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sentinel.auth.service import AgentIdentity
from sentinel.db.models import Role
from sentinel.gateway.arguments import find_problem
from sentinel.gateway.tool_server import ToolServer, ToolServerError
from sentinel.policy.engine import Decision, ToolRequest, evaluate
from sentinel.policy.model import Effect
from sentinel.policy.resources import InvalidPathError, extract_paths, normalise_arguments
from sentinel.policy.store import load_enabled_policies

logger = logging.getLogger(__name__)

_MAX_LOGGED_NAME = 128


class Outcome(StrEnum):
    BLOCKED = "blocked"
    SUCCEEDED = "succeeded"
    TOOL_ERROR = "tool_error"  # the tool ran and reported a failure
    UNAVAILABLE = "unavailable"  # no usable answer; the tool may or may not have run


@dataclass(frozen=True)
class Assessment:
    decision: Decision
    # What to forward if the decision permits it: exactly what the policies judged.
    arguments: dict[str, Any]


class GatewayService:
    def __init__(
        self,
        tool_server: ToolServer,
        session_factory: async_sessionmaker[AsyncSession],
        path_arguments: Collection[str],
    ) -> None:
        self._tool_server = tool_server
        self._session_factory = session_factory
        self._path_arguments = path_arguments

    async def list_tools(self) -> Mapping[str, Tool]:
        return await self._tool_server.tools()

    async def assess(self, role: Role, name: str, arguments: dict[str, Any]) -> Assessment:
        """Validate a call and apply the policies, without running anything."""

        def refuse(reason: str) -> Assessment:
            return Assessment(Decision(Effect.DENY, reason), {})

        tool = (await self._tool_server.tools()).get(name)
        if tool is None:
            return refuse("Unknown tool.")
        schema = tool.input_schema
        try:
            arguments = normalise_arguments(schema, arguments, self._path_arguments)
            if problem := find_problem(schema, arguments):
                return refuse(f"Invalid arguments: {problem}")
            paths = extract_paths(schema, arguments, self._path_arguments)
        except InvalidPathError as error:
            return refuse(f"Invalid arguments: {error}")
        async with self._session_factory() as db:
            policies = await load_enabled_policies(db)
        return Assessment(evaluate(policies, ToolRequest(role, name, arguments, paths)), arguments)

    async def call_tool(
        self, agent: AgentIdentity, name: str, arguments: dict[str, Any]
    ) -> CallToolResult:
        """Forward a call if, and only if, the decision is ALLOW."""
        started = time.perf_counter()
        decision: Decision | None = None
        try:
            assessment = await self.assess(agent.role, name, arguments)
        except ToolServerError:
            logger.exception("could not list tools")
            outcome, result = (
                Outcome.UNAVAILABLE,
                _error("The tool server is unavailable. The tool was not run."),
            )
        else:
            decision = assessment.decision
            if decision.effect is Effect.ALLOW:
                outcome, result = await self._forward(name, assessment.arguments)
            else:
                outcome, result = Outcome.BLOCKED, _error(_explain_refusal(decision))
        # Argument values stay out of the log, since they can hold sensitive content.
        logger.info(
            "tool call",
            extra={
                "tool": name[:_MAX_LOGGED_NAME],
                "decision": decision.effect if decision else None,
                "policy": decision.policy if decision else None,
                "outcome": outcome,
                "user_id": agent.user_id,
                "api_key_id": agent.api_key_id,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return result

    async def _forward(
        self, name: str, arguments: dict[str, Any]
    ) -> tuple[Outcome, CallToolResult]:
        try:
            result = await self._tool_server.call(name, arguments)
        except ToolServerError:
            logger.exception("tool call failed")
            return Outcome.UNAVAILABLE, _error(
                "The tool server did not give a usable answer. The tool may or may not have run."
            )
        return (Outcome.TOOL_ERROR if result.is_error else Outcome.SUCCEEDED), result


def _explain_refusal(decision: Decision) -> str:
    source = f" (policy: {decision.policy})" if decision.policy else ""
    if decision.effect is Effect.REQUIRE_APPROVAL:
        return (
            f"Not run by MCP Sentinel: this needs human approval, which cannot be requested yet. "
            f"{decision.reason}{source}"
        )
    return f"Blocked by MCP Sentinel: {decision.reason}{source}"


def _error(message: str) -> CallToolResult:
    """A refusal the agent's model can read, unlike a protocol error."""
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)
