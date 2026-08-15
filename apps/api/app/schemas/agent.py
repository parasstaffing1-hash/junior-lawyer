from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.actions import AgentActionStatus, AgentActionType
from app.models.agent import (
    AgentRecipe,
    AgentRunStatus,
    AgentStepKind,
    AgentStepStatus,
)


class MatterMemoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    matter_id: UUID
    issues_json: list[Any] = Field(default_factory=list)
    open_questions_json: list[Any] = Field(default_factory=list)
    strategy_notes: str | None = None
    snapshot_json: dict[str, Any] = Field(default_factory=dict)
    refreshed_at: datetime | None = None
    updated_at: datetime


class MatterMemoryUpdate(BaseModel):
    """Every field optional: editing the strategy must not blank the issues."""

    issues: list[Any] | None = None
    open_questions: list[Any] | None = None
    strategy_notes: str | None = None


class AgentRecipeRead(BaseModel):
    recipe: AgentRecipe
    title: str
    description: str
    step_count: int
    deterministic_step_count: int


class AgentStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    ordinal: int
    step_key: str
    label: str
    kind: AgentStepKind
    status: AgentStepStatus
    output_json: dict[str, Any] = Field(default_factory=dict)
    ai_run_id: UUID | None = None
    note: str | None = None
    error_message: str | None = None
    completed_at: datetime | None = None


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    matter_id: UUID
    recipe: AgentRecipe
    title: str
    status: AgentRunStatus
    output_language: str
    summary_json: dict[str, Any] = Field(default_factory=dict)
    plan_json: list[str] = Field(default_factory=list)
    ai_available: bool
    review_notes: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    error_message: str | None = None
    completed_at: datetime | None = None
    created_at: datetime


class AgentRunDetail(AgentRunRead):
    steps: list[AgentStepRead] = Field(default_factory=list)
    actions: list["AgentActionRead"] = Field(default_factory=list)


class AgentActionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    matter_id: UUID
    step_id: UUID | None = None
    action_type: AgentActionType
    title: str
    rationale: str | None = None
    target_service: str
    payload_json: dict = Field(default_factory=dict)
    status: AgentActionStatus
    result_json: dict = Field(default_factory=dict)
    approved_by: str | None = None
    approved_at: datetime | None = None
    executed_at: datetime | None = None
    error_message: str | None = None
    created_at: datetime


class AgentActionDecision(BaseModel):
    """The lawyer's call. Approving executes the handler; rejecting records it."""

    approved: bool
    notes: str | None = None


class AgentRunCreate(BaseModel):
    matter_id: UUID
    recipe: AgentRecipe = AgentRecipe.HEARING_PREP
    output_language: str = Field(default="en", pattern="^(en|hi|bilingual)$")
    #: Sending matter content to a hosted model is a confidentiality decision,
    #: so it stays off unless the caller asks for it — the same opt-in the
    #: reasoning API already requires. With no local model configured, AI steps
    #: are skipped rather than run remotely by default.
    allow_remote: bool = False
    #: Required when recipe is PLANNED: the ordered step keys the model
    #: proposed. Ignored for fixed recipes, which carry their own order.
    plan: list[str] | None = None


class AgentPlanProposal(BaseModel):
    """A proposed step list for the PLANNED recipe. The executor validates every
    key against the catalogue before running anything."""

    matter_id: UUID
    goal: str = Field(min_length=3, max_length=1000)
    output_language: str = Field(default="en", pattern="^(en|hi|bilingual)$")
    allow_remote: bool = False


class AgentPlanRead(BaseModel):
    goal: str
    plan: list[str]
    catalogue: list[dict]
    proposed_by: str
    note: str | None = None


class AgentRunReview(BaseModel):
    """The reviewer is taken from the session, not from here."""

    approved: bool
    notes: str | None = None
