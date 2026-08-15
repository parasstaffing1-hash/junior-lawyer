from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.agent import (
    AgentActionDecision,
    AgentActionRead,
    AgentPlanProposal,
    AgentPlanRead,
    AgentRecipeRead,
    AgentRunCreate,
    AgentRunDetail,
    AgentRunRead,
    AgentRunReview,
    MatterMemoryRead,
    MatterMemoryUpdate,
)
from app.services.agent import actions as actions_service
from app.services.agent import memory as memory_service
from app.services.agent import service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

# Every route here reads or writes matter content, so all of them sit behind
# require_actor — the same gate the evidence and procedure routers use.
router = APIRouter(prefix="/agent", tags=["agent-and-case-memory"])


@router.get("/recipes", response_model=list[AgentRecipeRead])
async def list_recipes():
    return service.list_recipes()


@router.get("/matters/{matter_id}/memory", response_model=MatterMemoryRead)
async def get_memory(matter_id: UUID, actor: ActorContext = Depends(require_actor), db: AsyncSession = Depends(get_db)):
    return await memory_service.get_or_create(db, matter_id)


@router.post("/matters/{matter_id}/memory/refresh", response_model=MatterMemoryRead)
async def refresh_memory(matter_id: UUID, actor: ActorContext = Depends(require_actor), db: AsyncSession = Depends(get_db)):
    """Recomputes the derived snapshot. The lawyer-owned fields are untouched."""
    return await memory_service.refresh(db, matter_id)


@router.patch("/matters/{matter_id}/memory", response_model=MatterMemoryRead)
async def update_memory(
    matter_id: UUID,
    payload: MatterMemoryUpdate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await memory_service.update(
        db,
        matter_id,
        issues=payload.issues,
        open_questions=payload.open_questions,
        strategy_notes=payload.strategy_notes,
    )


@router.post("/plans", response_model=AgentPlanRead)
async def propose_plan(payload: AgentPlanProposal, actor: ActorContext = Depends(require_actor), db: AsyncSession = Depends(get_db)):
    """Proposes an ordered step list for the PLANNED recipe. The proposal is
    validated; pass it back in /runs with recipe=planned to execute it."""
    return await service.propose_plan(
        db,
        payload.matter_id,
        payload.goal,
        output_language=payload.output_language,
        allow_remote=payload.allow_remote,
    )


@router.post("/runs", response_model=AgentRunDetail, status_code=status.HTTP_201_CREATED)
async def start_run(payload: AgentRunCreate, actor: ActorContext = Depends(require_actor), db: AsyncSession = Depends(get_db)):
    """Runs the recipe and returns it awaiting approval. Nothing is acted on."""
    return await service.start_run(
        db,
        payload.matter_id,
        payload.recipe,
        output_language=payload.output_language,
        allow_remote=payload.allow_remote,
        plan=payload.plan,
    )


@router.get("/runs", response_model=list[AgentRunRead])
async def list_runs(
    matter_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_runs(db, matter_id=matter_id, limit=limit)


@router.get("/runs/{run_id}", response_model=AgentRunDetail)
async def get_run(run_id: UUID, actor: ActorContext = Depends(require_actor), db: AsyncSession = Depends(get_db)):
    return await service.get_run(db, run_id)


@router.patch("/runs/{run_id}/review", response_model=AgentRunDetail)
async def review_run(
    run_id: UUID,
    payload: AgentRunReview,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    # The reviewer is whoever is signed in, not whoever the request claims —
    # this record is the audit trail for a decision a lawyer is answerable for.
    return await service.review_run(
        db, run_id, approved=payload.approved, notes=payload.notes, reviewer=actor.display_name
    )


@router.get("/runs/{run_id}/actions", response_model=list[AgentActionRead])
async def list_actions(
    run_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Proposals the run has made. Nothing here has executed — each waits on
    the lawyer's decision."""
    return [
        AgentActionRead.model_validate(row)
        for row in await actions_service.list_actions(db, run_id)
    ]


@router.patch(
    "/runs/{run_id}/actions/{action_id}/approve", response_model=AgentActionRead
)
async def decide_action(
    run_id: UUID,
    action_id: UUID,
    payload: AgentActionDecision,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """The lawyer's decision on one proposed action. Approval executes the
    handler against the target service; rejection records the decision. The
    actor from the session is the recorded approver — the audit trail."""
    action = await actions_service.approve_and_execute(
        db, actor, action_id, approved=payload.approved, notes=payload.notes
    )
    return AgentActionRead.model_validate(action)
