"""What happens to each tool call."""

import logging
import time
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Any

from mcp.types import CallToolResult, TextContent, Tool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sentinel.approvals import store as approvals
from sentinel.auth.service import AgentIdentity, find_agent
from sentinel.db.models import ApprovalRequest, ApprovalStatus, Role
from sentinel.gateway.approval_tool import (
    CHECK_APPROVAL,
    describe_held_call,
    describe_request,
    parse_request_id,
)
from sentinel.gateway.arguments import find_problem
from sentinel.gateway.tool_server import ToolServer, ToolServerError
from sentinel.policy.engine import Decision, ToolRequest, evaluate
from sentinel.policy.model import Effect
from sentinel.policy.resources import InvalidPathError, extract_paths, normalise_arguments
from sentinel.policy.store import load_enabled_policies

logger = logging.getLogger(__name__)

_MAX_LOGGED_NAME = 128
_MAX_NOTE = 300
_MAX_STORED_RESULT = 256 * 1024


class Outcome(StrEnum):
    BLOCKED = "blocked"
    HELD = "held"  # waiting for approval
    SUCCEEDED = "succeeded"
    TOOL_ERROR = "tool_error"  # the tool ran and reported a failure
    UNAVAILABLE = "unavailable"  # no usable answer; the tool may or may not have run


_APPROVAL_STATUS = {
    Outcome.SUCCEEDED: ApprovalStatus.SUCCEEDED,
    Outcome.TOOL_ERROR: ApprovalStatus.TOOL_ERROR,
    Outcome.UNAVAILABLE: ApprovalStatus.UNKNOWN,
}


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
        approval_time_to_live: timedelta,
    ) -> None:
        self._tool_server = tool_server
        self._session_factory = session_factory
        self._path_arguments = path_arguments
        self._approval_time_to_live = approval_time_to_live

    async def list_tools(self) -> Mapping[str, Tool]:
        # Last, so a tool server cannot replace the gateway's own tool with one of that name.
        return {**await self._tool_server.tools(), CHECK_APPROVAL.name: CHECK_APPROVAL}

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
        """Run a call if policy allows it, hold it if a person must decide, or refuse it."""
        if name == CHECK_APPROVAL.name:
            return await self._check_approval(agent, arguments)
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
            elif decision.effect is Effect.REQUIRE_APPROVAL:
                outcome, result = await self._hold(agent, name, assessment)
            else:
                source = f" (policy: {decision.policy})" if decision.policy else ""
                outcome, result = (
                    Outcome.BLOCKED,
                    _error(f"Blocked by MCP Sentinel: {decision.reason}{source}"),
                )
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

    async def run_approved(self, request: ApprovalRequest, approver_id: uuid.UUID) -> bool:
        """Run a held call that a person approved. False if it was no longer theirs to decide.

        Raises ToolServerError, leaving the request waiting, if the call cannot be checked.
        """
        problem = await self._find_change_since_held(request)
        async with self._session_factory() as db:
            if problem:
                return await approvals.decide(
                    db, request.id, ApprovalStatus.BLOCKED, approver_id, problem
                )
            # This commits before the tool runs. Whatever happens next, including a crash, the
            # request can never be claimed again.
            if not await approvals.decide(db, request.id, ApprovalStatus.EXECUTING, approver_id):
                return False
        started = time.perf_counter()
        outcome, result = await self._forward(request.tool, request.arguments)
        logger.info(
            "approved call",
            extra={
                "approval_id": request.id,
                "tool": request.tool,
                "outcome": outcome,
                "approver_id": approver_id,
                "user_id": request.user_id,
                "api_key_id": request.api_key_id,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        async with self._session_factory() as db:
            await approvals.record_outcome(
                db, request.id, _APPROVAL_STATUS[outcome], _storable(result)
            )
        return True

    async def _find_change_since_held(self, request: ApprovalRequest) -> str | None:
        """Time has passed, so check everything again. Returns why the call may not run."""
        async with self._session_factory() as db:
            agent = await find_agent(db, request.api_key_id)
        if agent is None:
            return "The agent's API key or account is no longer active."
        assessment = await self.assess(agent.role, request.tool, request.arguments)
        if assessment.decision.effect is Effect.DENY:
            return f"Now denied: {assessment.decision.reason}"[:_MAX_NOTE]
        if not approvals.same_arguments(assessment.arguments, request.arguments):
            # For example, the tool gained an argument whose default the approver never saw.
            return "The tool has changed since this was requested."
        return None

    async def _hold(
        self, agent: AgentIdentity, name: str, assessment: Assessment
    ) -> tuple[Outcome, CallToolResult]:
        async with self._session_factory() as db:
            try:
                request = await approvals.open_request(
                    db,
                    agent,
                    name,
                    assessment.arguments,
                    assessment.decision,
                    self._approval_time_to_live,
                )
            except approvals.TooManyPendingError:
                return Outcome.BLOCKED, _error(
                    "Blocked by MCP Sentinel: too many of your calls are already waiting for "
                    "approval."
                )
        return Outcome.HELD, describe_held_call(request)

    async def _check_approval(
        self, agent: AgentIdentity, arguments: dict[str, Any]
    ) -> CallToolResult:
        if problem := find_problem(CHECK_APPROVAL.input_schema, arguments):
            return _error(f"Invalid arguments: {problem}")
        request_id = parse_request_id(arguments["request_id"])
        request = None
        if request_id is not None:
            async with self._session_factory() as db:
                request = await approvals.get_request(db, request_id)
        if request is None or request.api_key_id != agent.api_key_id:
            return _error("You have no approval request with that ID.")
        return describe_request(request)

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


def _storable(result: CallToolResult) -> dict[str, Any]:
    if len(result.model_dump_json()) > _MAX_STORED_RESULT:
        note = TextContent(type="text", text="(The tool's answer was too large to keep.)")
        result = CallToolResult(content=[note], is_error=result.is_error)
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)


def _error(message: str) -> CallToolResult:
    """A refusal the agent's model can read, unlike a protocol error."""
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)
