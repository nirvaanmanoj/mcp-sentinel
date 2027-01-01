"""The tool agents use to follow up on a call that needed approval.

The gateway answers it itself. It only reads, and shows an agent nothing but its own requests.
"""

import uuid

from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

from sentinel.db.models import ApprovalRequest, ApprovalStatus

CHECK_APPROVAL = Tool(
    name="sentinel_check_approval",
    description=(
        "Check on a call that MCP Sentinel held for human approval. Returns whether it is still "
        "waiting, was refused, or was approved and run, including the result."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "request_id": {"type": "string", "description": "The ID given when the call was held."}
        },
        "required": ["request_id"],
        "additionalProperties": False,
    },
    annotations=ToolAnnotations(read_only_hint=True),
)

REQUEST_ID_META = "mcp-sentinel/approval-request-id"

_MESSAGES = {
    ApprovalStatus.PENDING: "Still waiting for a decision. The call has not been run.",
    ApprovalStatus.EXPIRED: "Nobody decided in time. The call was not run.",
    ApprovalStatus.REJECTED: "Rejected. The call was not run.",
    ApprovalStatus.BLOCKED: "No longer permitted, so it was not run.",
    ApprovalStatus.EXECUTING: "Approved and running now. Check again shortly.",
    ApprovalStatus.UNKNOWN: "Approved, but the outcome is unknown. It may or may not have run.",
}


def describe_held_call(request: ApprovalRequest) -> CallToolResult:
    """The answer to a call that now waits for approval.

    Marked as an error because the operation has not happened, and an agent that overlooks the text
    must not believe it has.
    """
    message = (
        f"NOT RUN YET: this call needs human approval. {request.reason} "
        f"Request ID: {request.id}. If approved before {request.expires_at:%Y-%m-%d %H:%M} UTC, "
        f"MCP Sentinel runs it for you, so do not send it again. "
        f"Use {CHECK_APPROVAL.name} with this ID to follow up."
    )
    return CallToolResult(
        content=[TextContent(type="text", text=message)],
        is_error=True,
        _meta={REQUEST_ID_META: str(request.id)},
    )


def describe_request(request: ApprovalRequest) -> CallToolResult:
    status = request.effective_status
    if status in (ApprovalStatus.SUCCEEDED, ApprovalStatus.TOOL_ERROR):
        result = CallToolResult.model_validate(request.result)
        heading = TextContent(type="text", text="Approved and run. The tool returned:")
        return result.model_copy(update={"content": [heading, *result.content]})
    message = _MESSAGES[status]
    if request.note:
        message += f" Note: {request.note}"
    waiting = status in (ApprovalStatus.PENDING, ApprovalStatus.EXECUTING)
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=not waiting)


def parse_request_id(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None
