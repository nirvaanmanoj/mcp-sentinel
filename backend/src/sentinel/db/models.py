"""Database tables."""

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    String,
    and_,
    case,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    column_property,
    mapped_column,
    relationship,
)


class Base(DeclarativeBase):
    # Explicit names keep Alembic migrations reversible.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012


class Role(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    VIEWER = "viewer"


class User(Base):
    """A human account. Deactivated rather than deleted, so history stays attributable."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)  # always lowercase
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(
        Enum(
            Role,
            name="role",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda roles: [role.value for role in roles],
        )
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UserSession(Base):
    """A dashboard login. Only the token's hash is stored."""

    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]

    user: Mapped[User] = relationship(lazy="raise")


class ApiKey(Base):
    """A credential an AI agent uses at the gateway, acting with its owner's role."""

    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    # First characters of the key, so people can tell keys apart. Not enough to use one.
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]

    user: Mapped[User] = relationship(lazy="raise")


class Policy(Base):
    """A rule about tool calls. Its meaning is defined by sentinel.policy.model."""

    __tablename__ = "policies"
    __table_args__ = (
        CheckConstraint("effect IN ('allow', 'deny', 'require_approval')", name="effect"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    explanation: Mapped[str] = mapped_column(String(300))
    effect: Mapped[str] = mapped_column(String(20))
    roles: Mapped[list[str]] = mapped_column(JSONB)
    tools: Mapped[list[str]] = mapped_column(JSONB)
    paths: Mapped[list[str]] = mapped_column(JSONB)
    conditions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    enabled: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    EXPIRED = "expired"  # never stored: see ApprovalRequest.effective_status
    REJECTED = "rejected"
    BLOCKED = "blocked"  # approved, but by then no longer permitted
    EXECUTING = "executing"
    SUCCEEDED = "succeeded"
    TOOL_ERROR = "tool_error"  # the tool ran and reported a failure
    UNKNOWN = "unknown"  # no usable answer; the tool may or may not have run


# Comfortably longer than the gateway waits for a tool.
EXECUTION_LIMIT = timedelta(minutes=2)


class ApprovalRequest(Base):
    """A tool call held until a person decides, and what came of it."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'rejected', 'blocked', 'executing', "
            "'succeeded', 'tool_error', 'unknown')",
            name="status",
        ),
        Index("ix_approval_requests_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    api_key_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("api_keys.id", ondelete="RESTRICT"), index=True
    )
    tool: Mapped[str] = mapped_column(String(128))
    # Exactly what was judged, what the person sees and what will run.
    # JSON rather than JSONB, which cannot hold the NUL characters a file may contain.
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON)
    policy: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column()
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column()
    note: Mapped[str | None] = mapped_column(String(300))
    finished_at: Mapped[datetime | None]
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    # Time passing changes these two states, so they are worked out on reading. A background job
    # doing it instead could stop, and leave old requests open to approval.
    effective_status: Mapped[ApprovalStatus] = column_property(
        case(
            (and_(status == "pending", expires_at <= func.now()), "expired"),
            # The server stopped between starting the call and recording its outcome.
            (and_(status == "executing", decided_at < func.now() - EXECUTION_LIMIT), "unknown"),
            else_=status,
        )
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="raise")
    api_key: Mapped[ApiKey] = relationship(lazy="raise")
    decided_by: Mapped[User | None] = relationship(foreign_keys=[decided_by_id], lazy="raise")


class AuditEvent(Base):
    """Something that happened. Database triggers refuse any change to a row.

    There are no foreign keys: the log must stand on its own, whatever happens to other tables.
    """

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_actor_user_id_id", "actor_user_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    request_id: Mapped[str | None] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(320))
    actor_user_id: Mapped[uuid.UUID | None]
    api_key_id: Mapped[uuid.UUID | None]
    api_key_name: Mapped[str | None] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(50))
    resource: Mapped[str | None] = mapped_column(String(1000))
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
    # Only for tool calls and decisions about them.
    tool: Mapped[str | None] = mapped_column(String(128))
    decision: Mapped[str | None] = mapped_column(String(20))
    policy: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str | None] = mapped_column(String(300))
    approval_id: Mapped[uuid.UUID | None] = mapped_column(index=True)


class OutcomeStatus(StrEnum):
    SUCCEEDED = "succeeded"
    TOOL_ERROR = "tool_error"  # the tool ran and reported a failure
    UNKNOWN = "unknown"  # no usable answer; the tool may or may not have run


class AuditOutcome(Base):
    """How a forwarded call ended. At most one per event, and just as unchangeable."""

    __tablename__ = "audit_outcomes"

    event_id: Mapped[int] = mapped_column(
        ForeignKey("audit_events.id", ondelete="RESTRICT"), primary_key=True
    )
    finished_at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int]
    error: Mapped[str | None] = mapped_column(String(300))
