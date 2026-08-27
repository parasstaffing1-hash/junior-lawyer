"""Agent actions: the agent may propose, the lawyer decides.

A run stops at AWAITING_APPROVAL; an action is the concrete next step the run
would like to take on the firm's systems — add a deadline, create a task,
draft a client update, request a document, move the matter stage, create an
invoice, schedule a follow-up. The action is *proposed*, never executed: it
stays PENDING until a lawyer approves it (PATCH /agent/runs/{id}/actions/
{action_id}/approve), and every execution writes an audit row.

`target_service` names the capability, `action_type` names the verb, and
`payload_json` holds the arguments for the service call — so the executor
never needs to interpret free text.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class AgentActionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentActionType(StrEnum):
    """The verbs the agent may propose against firm systems.

    Each maps to a handler that calls the target service; the handler is the
    only place that translates a payload into a service call.
    """

    ADD_DEADLINE = "add_deadline"
    CREATE_TASK = "create_task"
    DRAFT_CLIENT_UPDATE = "draft_client_update"
    REQUEST_DOCUMENT = "request_document"
    UPDATE_MATTER_STAGE = "update_matter_stage"
    CREATE_INVOICE = "create_invoice"
    CREATE_FOLLOW_UP = "create_follow_up"
    CREATE_HEARING = "create_hearing"
    CREATE_APPLICATION = "create_application"
    LOG_TIME = "log_time"


class AgentAction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "agent_actions"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    #: The run step that proposed this action, when there is one.
    step_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_steps.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action_type: Mapped[AgentActionType] = mapped_column(
        Enum(AgentActionType, native_enum=False), index=True
    )
    title: Mapped[str] = mapped_column(String(350))
    rationale: Mapped[str | None] = mapped_column(Text)
    target_service: Mapped[str] = mapped_column(String(120), index=True)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[AgentActionStatus] = mapped_column(
        Enum(AgentActionStatus, native_enum=False), default=AgentActionStatus.PENDING, index=True
    )
    #: Result summary written by the handler after execution.
    result_json: Mapped[dict] = mapped_column(JSON, default=dict)
    approved_by: Mapped[str | None] = mapped_column(String(250))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    run = relationship("AgentRun", back_populates="actions")
