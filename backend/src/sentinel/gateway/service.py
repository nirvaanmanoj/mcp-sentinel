"""What happens to each tool call."""

import logging
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from mcp.types import CallToolResult, TextContent, Tool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sentinel.approvals import store as approvals
from sentinel.audit import recorder as audit
from sentinel.audit.queries import APPROVED, TOOL_CALL
from sentinel.audit.recorder import Actor
from sentinel.audit.redaction import redact_arguments
from sentinel.auth.service import AgentIdentity, find_agent
from sentinel.db.models import ApprovalRequest, ApprovalStatus, OutcomeStatus, Role, User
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

_MAX_NOTE = 300
_MAX_STORED_RESULT = 256 * 1024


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
            # Arguments as far as they were understood, for the audit log.
            return Assessment(Decision(Effect.DENY, reason), arguments)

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
        assessment = await self._assess_or_refuse(agent.role, name, arguments)
        decision = assessment.decision
        held: ApprovalRequest | None = None
        # The event is committed before anything runs. If it cannot be written this raises, and the
        # call goes no further: nothing may happen without a trace.
        async with self._session_factory() as db:
            if decision.effect is Effect.REQUIRE_APPROVAL:
                try:
                    held = await approvals.open_request(
                        db, agent, name, assessment.arguments, decision, self._approval_time_to_live
                    )
                except approvals.TooManyPendingError:
                    decision = Decision(
                        Effect.DENY, "Too many of your calls are already waiting for approval."
                    )
            event = audit.record(
                db,
                Actor.from_agent(agent),
                TOOL_CALL,
                resource=self._describe_resource(assessment.arguments),
                details=redact_arguments(assessment.arguments, self._path_arguments),
                tool=name,
                decision=decision,
                approval_id=held.id if held else None,
            )
            await db.commit()

        if held:
            return describe_held_call(held)
        if decision.effect is not Effect.ALLOW:
            source = f" (policy: {decision.policy})" if decision.policy else ""
            return _error(f"Blocked by MCP Sentinel: {decision.reason}{source}")
        status, result, duration_ms = await self._forward(name, assessment.arguments)
        await audit.try_record_outcome(self._session_factory, event.id, status, duration_ms)
        return result

    async def _assess_or_refuse(
        self, role: Role, name: str, arguments: dict[str, Any]
    ) -> Assessment:
        """Turn any failure to assess a call into a refusal, so that it is audited like others."""
        try:
            return await self.assess(role, name, arguments)
        except ToolServerError:
            logger.exception("could not list tools")
            reason = "The tool server is unavailable. The tool was not run."
        except Exception:
            logger.exception("could not evaluate policies")
            reason = "The policies could not be evaluated. The tool was not run."
        return Assessment(Decision(Effect.DENY, reason), arguments)

    async def run_approved(self, request: ApprovalRequest, approver: User) -> bool:
        """Run a held call that a person approved. False if it was no longer theirs to decide.

        Raises ToolServerError, leaving the request waiting, if the call cannot be checked.
        """
        problem = await self._find_change_since_held(request)
        status = ApprovalStatus.BLOCKED if problem else ApprovalStatus.EXECUTING
        # This commits before the tool runs. Whatever happens next, including a crash, the request
        # can never be claimed again, and the approval is on record.
        async with self._session_factory() as db:
            if not await approvals.decide(db, request.id, status, approver.id, problem):
                return False
            event = audit.record(
                db,
                Actor.from_user(approver),
                "approval.blocked" if problem else APPROVED,
                resource=self._describe_resource(request.arguments),
                details={"note": problem} if problem else {},
                tool=request.tool,
                approval_id=request.id,
            )
            await db.commit()
        if problem:
            return True

        outcome, result, duration_ms = await self._forward(request.tool, request.arguments)
        async with self._session_factory() as db:
            await approvals.record_outcome(
                db, request.id, ApprovalStatus(outcome), _storable(result)
            )
            audit.record_outcome(db, event.id, outcome, duration_ms)
            await db.commit()
        return True

    async def reject(self, request: ApprovalRequest, rejecter: User, note: str | None) -> bool:
        """Refuse a held call for good. False if it was no longer waiting."""
        async with self._session_factory() as db:
            if not await approvals.decide(
                db, request.id, ApprovalStatus.REJECTED, rejecter.id, note
            ):
                return False
            audit.record(
                db,
                Actor.from_user(rejecter),
                "approval.rejected",
                resource=self._describe_resource(request.arguments),
                details={"note": note} if note else {},
                tool=request.tool,
                approval_id=request.id,
            )
            await db.commit()
        return True

    def _describe_resource(self, arguments: dict[str, Any]) -> str | None:
        """The paths a call refers to."""
        values = (arguments.get(name) for name in self._path_arguments)
        return ", ".join(value for value in values if isinstance(value, str)) or None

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
    ) -> tuple[OutcomeStatus, CallToolResult, float]:
        """Run the tool. Returns how it ended, its answer and the time taken in milliseconds."""
        started = time.perf_counter()
        try:
            result = await self._tool_server.call(name, arguments)
            status = OutcomeStatus.TOOL_ERROR if result.is_error else OutcomeStatus.SUCCEEDED
        except ToolServerError:
            logger.exception("tool call failed")
            status = OutcomeStatus.UNKNOWN
            result = _error(
                "The tool server did not give a usable answer. The tool may or may not have run."
            )
        return status, result, (time.perf_counter() - started) * 1000


def _storable(result: CallToolResult) -> dict[str, Any]:
    if len(result.model_dump_json()) > _MAX_STORED_RESULT:
        note = TextContent(type="text", text="(The tool's answer was too large to keep.)")
        result = CallToolResult(content=[note], is_error=result.is_error)
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)


def _error(message: str) -> CallToolResult:
    """A refusal the agent's model can read, unlike a protocol error."""
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)
