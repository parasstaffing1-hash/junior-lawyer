from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from app.models.actions import AgentActionType


class CopilotChatRequest(BaseModel):
    matter_id: UUID
    message: str = Field(min_length=2, max_length=2000)
    output_language: str = "en"
    allow_remote: bool = False


class CopilotActionProposalRead(BaseModel):
    id: UUID
    action_type: AgentActionType
    title: str
    rationale: str | None = None
    target_service: str
    status: str


class CopilotChatRead(BaseModel):
    run_id: UUID
    answer: str
    mode: str
    ai_run_id: UUID | None = None
    proposed_actions: list[CopilotActionProposalRead] = Field(default_factory=list)
