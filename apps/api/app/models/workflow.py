"""Firm-authored workflows: recipes become persisted, editable definitions.

Recipes today are code rows in `services/agent/recipes.py`. A workflow is the
same shape as a row a firm can build: an ordered list of steps, each naming a
step type from the catalogue (deterministic engine, AI task, or tool call), a
task type when it is an AI step, and per-step configuration. A definition is
validated before it can run and versioned so a run records the definition
version that produced it — the audit answer to "which recipe did this run
execute?"
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class WorkflowStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"


class WorkflowStepKind(StrEnum):
    #: Calls a rule engine from the agent executor's deterministic registry.
    DETERMINISTIC = "deterministic"
    #: Calls an AITaskType. Skipped, not failed, when AI is unavailable.
    AI = "ai"


class WorkflowDefinition(Base, UUIDMixin, TimestampMixin):
    """A firm-authored recipe. `recipe_key` is what a run stores on
    `agent_runs.recipe` — a string, since a firm may invent new keys."""

    __tablename__ = "workflow_definitions"
    __table_args__ = (
        UniqueConstraint("organization_id", "recipe_key", "version", name="uq_workflow_def_org_key_version"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    created_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), nullable=True
    )
    recipe_key: Mapped[str] = mapped_column(String(120), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, index=True)
    title: Mapped[str] = mapped_column(String(250))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[WorkflowStatus] = mapped_column(
        Enum(WorkflowStatus, native_enum=False), default=WorkflowStatus.DRAFT, index=True
    )
    #: Source recipe when seeded from a built-in, so upgrades can be diffed.
    source_recipe: Mapped[str | None] = mapped_column(String(120), nullable=True)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    steps = relationship(
        "WorkflowStep",
        back_populates="definition",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="WorkflowStep.position",
    )


class WorkflowStep(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "workflow_steps"
    __table_args__ = (
        UniqueConstraint("definition_id", "position", name="uq_workflow_step_position"),
    )

    definition_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflow_definitions.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, index=True)
    #: The catalogue key: a deterministic engine key or an AI step key.
    step_key: Mapped[str] = mapped_column(String(120), index=True)
    label: Mapped[str] = mapped_column(String(250))
    kind: Mapped[WorkflowStepKind] = mapped_column(
        Enum(WorkflowStepKind, native_enum=False), index=True
    )
    #: AI steps only. The AITaskType that does the work.
    task_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: AI steps only. Prompt template with $name placeholders.
    query_template: Mapped[str | None] = mapped_column(Text)
    #: Deterministic tool names the AI step may call.
    tools_json: Mapped[list] = mapped_column(JSON, default=list)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    definition = relationship("WorkflowDefinition", back_populates="steps")
