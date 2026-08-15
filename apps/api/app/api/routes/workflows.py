from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.agent import AgentRunDetail
from app.schemas.workflow import (
    WorkflowDefinitionCreate,
    WorkflowDefinitionDetail,
    WorkflowDefinitionRead,
    WorkflowDefinitionUpdate,
    WorkflowRunRequest,
)
from app.services.agent import workflow as workflow_service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/agent/workflows", tags=["agent-workflow-builder"])


@router.get("/step-types")
async def step_types():
    """The step-type catalogue a firm can build from: deterministic engines,
    AI tasks, tool calls. Same source of truth as the PLANNED recipe."""
    return workflow_service.step_type_catalogue()


@router.post("/seed", response_model=list[WorkflowDefinitionRead])
async def seed_builtin(
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Copies the built-in recipes into the firm's editable definitions."""
    await workflow_service.seed_builtin_workflows(db, actor)
    return [
        WorkflowDefinitionRead.model_validate(row)
        for row in await workflow_service.list_definitions(db, actor)
    ]


@router.get("", response_model=list[WorkflowDefinitionRead])
async def list_definitions(
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return [
        WorkflowDefinitionRead.model_validate(row)
        for row in await workflow_service.list_definitions(db, actor)
    ]


@router.post("", response_model=WorkflowDefinitionDetail, status_code=status.HTTP_201_CREATED)
async def create_definition(
    payload: WorkflowDefinitionCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return WorkflowDefinitionDetail.model_validate(
        await workflow_service.create_definition(
            db,
            actor,
            recipe_key=payload.recipe_key,
            title=payload.title,
            description=payload.description,
            steps=[step.model_dump() for step in payload.steps],
        )
    )


@router.get("/{definition_id}", response_model=WorkflowDefinitionDetail)
async def get_definition(
    definition_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return WorkflowDefinitionDetail.model_validate(
        await workflow_service.get_definition(db, actor, definition_id)
    )


@router.patch("/{definition_id}", response_model=WorkflowDefinitionDetail)
async def update_definition(
    definition_id: UUID,
    payload: WorkflowDefinitionUpdate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return WorkflowDefinitionDetail.model_validate(
        await workflow_service.update_definition(
            db,
            actor,
            definition_id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            steps=[step.model_dump() for step in payload.steps] if payload.steps is not None else None,
        )
    )


@router.post("/{definition_id}/run", response_model=AgentRunDetail)
async def run_workflow(
    definition_id: UUID,
    payload: WorkflowRunRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Runs the firm's workflow through the executor. Stops at AWAITING_APPROVAL
    like every other run — a firm-authored workflow cannot act on its own."""
    run = await workflow_service.run_workflow(
        db,
        actor,
        definition_id,
        payload.matter_id,
        output_language=payload.output_language,
        allow_remote=payload.allow_remote,
    )
    return await get_run_detail(db, run.id)


async def get_run_detail(db: AsyncSession, run_id: UUID):
    from app.services.agent import service as agent_service

    return await agent_service.get_run(db, run_id)
