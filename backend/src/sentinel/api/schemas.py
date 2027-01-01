"""Request and response bodies.

Responses are built from these models, never from database rows directly, so a column such as
password_hash cannot leak by being forgotten.
"""

import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
)

from sentinel.audit.queries import EventRow
from sentinel.db.models import ApprovalRequest, ApprovalStatus, Role
from sentinel.policy.model import Effect, Explanation, PolicyDefinition

Email = Annotated[EmailStr, Field(max_length=320), AfterValidator(str.lower)]
Password = Annotated[SecretStr, Field(min_length=12, max_length=128)]
# No control characters: they have no place in a name and can disrupt logs and terminals.
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]


class RequestModel(BaseModel):
    # Reject unknown fields, so a typo fails loudly instead of being ignored.
    model_config = ConfigDict(extra="forbid")


class ResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginRequest(RequestModel):
    email: Email
    password: Annotated[SecretStr, Field(max_length=128)]


class PasswordChange(RequestModel):
    current_password: Annotated[SecretStr, Field(max_length=128)]
    new_password: Password


class UserOut(ResponseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: Role
    is_active: bool
    created_at: datetime


class LoginResponse(ResponseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105  # not a secret
    expires_at: datetime
    user: UserOut


class CurrentUser(UserOut):
    permissions: list[str]


class UserCreate(RequestModel):
    email: Email
    display_name: Name
    password: Password
    role: Role


class UserUpdate(RequestModel):
    """Omitted fields are left unchanged."""

    display_name: Name | None = None
    role: Role | None = None
    is_active: bool | None = None


class ApiKeyCreate(RequestModel):
    name: Name
    expires_at: AwareDatetime | None = None
    user_id: uuid.UUID | None = Field(
        default=None, description="Owner of the key. Administrators only; defaults to yourself."
    )


class ApiKeyOut(ResponseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="The full key. Shown once; it cannot be retrieved again.")


class AgentIdentityOut(ResponseModel):
    user_id: uuid.UUID
    user_email: str
    role: Role
    api_key_id: uuid.UUID
    api_key_name: str


class PolicyOut(PolicyDefinition):
    # Unlike a request, the database row has columns this model does not list.
    model_config = ConfigDict(extra="ignore", from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class PolicyTest(RequestModel):
    role: Role
    tool: Annotated[str, Field(max_length=128)]
    arguments: dict[str, Any] = {}


class DecisionOut(ResponseModel):
    effect: Effect
    reason: str
    policy: str | None = Field(description="The deciding policy, or null if none matched.")


class Rejection(RequestModel):
    note: Annotated[Explanation | None, Field(description="Shown to the agent.")] = None


class ApprovalOut(ResponseModel):
    id: uuid.UUID
    status: ApprovalStatus
    requested_by: str
    api_key_name: str
    tool: str
    arguments: dict[str, Any]
    arguments_text: str = Field(
        description="The arguments as JSON text, to show a person exactly what would run. "
        "Browsers round large numbers when they parse `arguments`."
    )
    policy: str | None
    reason: str
    created_at: datetime
    expires_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    note: str | None
    finished_at: datetime | None
    result: dict[str, Any] | None = Field(description="What the tool returned, if it was run.")

    @classmethod
    def from_row(cls, row: ApprovalRequest) -> "ApprovalOut":
        return cls(
            id=row.id,
            status=row.effective_status,
            requested_by=row.user.email,
            api_key_name=row.api_key.name,
            tool=row.tool,
            arguments=row.arguments,
            arguments_text=json.dumps(row.arguments, indent=2, ensure_ascii=False),
            policy=row.policy,
            reason=row.reason,
            created_at=row.created_at,
            expires_at=row.expires_at,
            decided_by=row.decided_by.email if row.decided_by else None,
            decided_at=row.decided_at,
            note=row.note,
            finished_at=row.finished_at,
            result=row.result,
        )


class AuditEventOut(ResponseModel):
    id: int
    occurred_at: datetime
    request_id: str | None
    actor: str
    api_key_name: str | None
    action: str
    resource: str | None
    details: dict[str, Any] = Field(description="Redacted arguments, or what was changed.")
    tool: str | None
    decision: Effect | None
    policy: str | None
    reason: str | None
    approval_id: uuid.UUID | None
    execution: str | None = Field(description="Whether the tool ran, and how that ended.")
    duration_ms: int | None
    error: str | None

    @classmethod
    def from_row(cls, row: EventRow) -> "AuditEventOut":
        event, outcome = row.event, row.outcome
        return cls(
            id=event.id,
            occurred_at=event.occurred_at,
            request_id=event.request_id,
            actor=event.actor,
            api_key_name=event.api_key_name,
            action=event.action,
            resource=event.resource,
            details=event.details,
            tool=event.tool,
            decision=Effect(event.decision) if event.decision else None,
            policy=event.policy,
            reason=event.reason,
            approval_id=event.approval_id,
            execution=row.execution,
            duration_ms=outcome.duration_ms if outcome else None,
            error=outcome.error if outcome else None,
        )


class AuditPage(ResponseModel):
    events: list[AuditEventOut]
    next_before: int | None = Field(description="Pass as `before` for the next page.")


class AuditSummary(ResponseModel):
    hours: int
    total: int
    allowed: int
    denied: int
    held: int
    pending_approvals: int
