from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.workflow import WorkflowStatus, WorkflowStepKind


class WorkflowStepCreate(BaseModel):
    step_key: str = Field(min_length=1, max_length=120)
    label: str | None = Field(default=None, max_length=250)
    kind: WorkflowStepKind
    task_type: str | None = Field(default=None, max_length=80)
    query_template: str | None = None
    tools: list[str] = Field(default_factory=list)
    config: dict = Field(default_factory=dict)
    enabled: bool = True


class WorkflowDefinitionCreate(BaseModel):
    recipe_key: str = Field(min_length=2, max_length=120, pattern=r"^[a-z][a-z0-9_]*$")
    title: str = Field(min_length=2, max_length=250)
    description: str | None = None
    steps: list[WorkflowStepCreate] = Field(min_length=1)


class WorkflowStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    position: int
    step_key: str
    label: str
    kind: WorkflowStepKind
    task_type: str | None
    query_template: str | None
    tools_json: list = Field(default_factory=list)
    config_json: dict = Field(default_factory=dict)
    enabled: bool


class WorkflowDefinitionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    recipe_key: str
    version: int
    title: str
    description: str | None
    status: WorkflowStatus
    source_recipe: str | None
    run_count: int
    last_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowDefinitionDetail(WorkflowDefinitionRead):
    steps: list[WorkflowStepRead] = Field(default_factory=list)


class WorkflowDefinitionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=250)
    description: str | None = None
    status: WorkflowStatus | None = None
    steps: list[WorkflowStepCreate] | None = None


class WorkflowRunRequest(BaseModel):
    matter_id: UUID
    output_language: str = Field(default="en", pattern="^(en|hi|bilingual)$")
    allow_remote: bool = False
