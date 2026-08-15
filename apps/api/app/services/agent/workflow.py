"""Workflow builder: firms define recipes as persisted, validated definitions.

The executor boundary stays with `service.start_run`: a workflow definition is
compiled into the same StepSpec shape a code recipe uses, then handed to the
existing executor. That means every guarantee the executor already has —
deterministic-first, AI skipped not failed, stop at the lawyer — holds for
firm-authored workflows too.

Validation is the part that is new. A firm's definition must be safe to run,
so before anything executes we reject:

* an empty step list;
* a step key the catalogue does not know (a typo becomes a visible error at
  save time, not a failed run);
* an AI step without a task type (nothing would know what to call);
* a deterministic step carrying a task type (the engine ignores prompts);
* unknown tool names on an AI step.

Cycles are structurally impossible — a definition is an ordered list, not a
graph — but a firm may later add branches, so the validator checks the
defensive `depends_on` metadata for a cycle and refuses it.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import AgentRecipe, AgentStepKind
from app.models.ai import AITaskType
from app.models.workflow import (
    WorkflowDefinition,
    WorkflowStatus,
    WorkflowStep,
    WorkflowStepKind,
)
from app.services.agent import service as agent_service
from app.services.agent.recipes import RECIPES, StepSpec
from app.services.ai.tools import REGISTRY as TOOL_REGISTRY
from app.services.security.context import ActorContext


def step_type_catalogue() -> list[dict]:
    """The step types a workflow may use, drawn from the same catalogue the
    PLANNED recipe validates against — one source of truth for both."""
    return [
        {"key": item["key"], "label": item["label"], "kind": item["kind"]}
        for item in agent_service.STEP_CATALOGUE
    ]


def _known_step_keys() -> set[str]:
    return {item["key"] for item in agent_service.STEP_CATALOGUE}


def _validate_steps(steps: list[dict]) -> None:
    """Raises HTTP 422 on the first invalid step. This runs at save time and
    again immediately before execution, so a definition cannot be edited into
    a broken state and then run."""
    known = _known_step_keys()
    if not steps:
        raise HTTPException(422, "A workflow must contain at least one step")
    for index, step in enumerate(steps):
        key = step.get("step_key")
        if key not in known:
            raise HTTPException(422, f"Step {index + 1}: unknown step key '{key}'")
        kind = step.get("kind")
        task_type = step.get("task_type")
        if kind == WorkflowStepKind.AI:
            if not task_type:
                raise HTTPException(422, f"Step {index + 1} ('{key}'): an AI step needs a task type")
            if task_type not in {t.value for t in AITaskType}:
                raise HTTPException(422, f"Step {index + 1} ('{key}'): unknown task type '{task_type}'")
            for tool in step.get("tools", []) or []:
                if tool not in TOOL_REGISTRY:
                    raise HTTPException(422, f"Step {index + 1} ('{key}'): unknown tool '{tool}'")
        elif kind == WorkflowStepKind.DETERMINISTIC:
            if task_type:
                raise HTTPException(422, f"Step {index + 1} ('{key}'): a deterministic step cannot carry a task type")
        else:
            raise HTTPException(422, f"Step {index + 1}: kind must be deterministic or ai")

    # Defensive cycle check over optional depends_on metadata.
    depends: dict[str, set[str]] = {}
    for step in steps:
        deps = set(step.get("depends_on", []) or [])
        if deps - known:
            raise HTTPException(422, f"Step '{step.get('step_key')}' depends on unknown step key(s)")
        depends[step["step_key"]] = deps
    for key in depends:
        seen: set[str] = set()
        stack: list[str] = [key]
        while stack:
            current = stack.pop()
            if current in seen:
                raise HTTPException(422, f"Workflow contains a dependency cycle at '{current}'")
            seen.add(current)
            stack.extend(depends.get(current, ()))


async def _org_definition(db: AsyncSession, actor: ActorContext, definition_id: UUID) -> WorkflowDefinition:
    row = await db.scalar(
        select(WorkflowDefinition).where(WorkflowDefinition.id == definition_id, WorkflowDefinition.organization_id == actor.organization_id)
    )
    if not row:
        raise HTTPException(404, "Workflow definition not found")
    return row


async def create_definition(
    db: AsyncSession,
    actor: ActorContext,
    *,
    recipe_key: str,
    title: str,
    description: str | None,
    steps: list[dict],
) -> WorkflowDefinition:
    _validate_steps(steps)
    existing = await db.scalar(
        select(WorkflowDefinition).where(
            WorkflowDefinition.organization_id == actor.organization_id,
            WorkflowDefinition.recipe_key == recipe_key,
        )
    )
    version = (existing.version + 1) if existing else 1
    row = WorkflowDefinition(
        organization_id=actor.organization_id,
        created_by_membership_id=actor.membership_id,
        recipe_key=recipe_key,
        version=version,
        title=title,
        description=description,
        status=WorkflowStatus.DRAFT,
        metadata_json={"builder": "firm"},
    )
    db.add(row)
    await db.flush()
    for position, step in enumerate(steps):
        db.add(
            WorkflowStep(
                definition_id=row.id,
                position=position,
                step_key=step["step_key"],
                label=step.get("label") or step["step_key"],
                kind=WorkflowStepKind(step["kind"]),
                task_type=step.get("task_type"),
                query_template=step.get("query_template"),
                tools_json=step.get("tools", []) or [],
                config_json=step.get("config", {}) or {},
                enabled=step.get("enabled", True),
            )
        )
    await db.commit()
    return await _org_definition(db, actor, row.id)


async def list_definitions(db: AsyncSession, actor: ActorContext) -> list[WorkflowDefinition]:
    rows = await db.scalars(
        select(WorkflowDefinition)
        .where(WorkflowDefinition.organization_id == actor.organization_id)
        .order_by(WorkflowDefinition.updated_at.desc())
    )
    return list(rows.all())


async def get_definition(db: AsyncSession, actor: ActorContext, definition_id: UUID) -> WorkflowDefinition:
    return await _org_definition(db, actor, definition_id)


async def update_definition(
    db: AsyncSession,
    actor: ActorContext,
    definition_id: UUID,
    *,
    title: str | None,
    description: str | None,
    status: WorkflowStatus | None,
    steps: list[dict] | None,
) -> WorkflowDefinition:
    row = await _org_definition(db, actor, definition_id)
    if steps is not None:
        _validate_steps(steps)
    if title is not None:
        row.title = title
    if description is not None:
        row.description = description
    if status is not None:
        if status is WorkflowStatus.ACTIVE and not row.steps:
            raise HTTPException(422, "An active workflow must have steps")
        row.status = status
    if steps is not None:
        for existing in list(row.steps):
            await db.delete(existing)
        await db.flush()
        for position, step in enumerate(steps):
            db.add(
                WorkflowStep(
                    definition_id=row.id,
                    position=position,
                    step_key=step["step_key"],
                    label=step.get("label") or step["step_key"],
                    kind=WorkflowStepKind(step["kind"]),
                    task_type=step.get("task_type"),
                    query_template=step.get("query_template"),
                    tools_json=step.get("tools", []) or [],
                    config_json=step.get("config", {}) or {},
                    enabled=step.get("enabled", True),
                )
            )
    await db.commit()
    return await _org_definition(db, actor, definition_id)


async def seed_builtin_workflows(db: AsyncSession, actor: ActorContext) -> int:
    """Copies the built-in recipes into the firm's own editable definitions.
    Idempotent: an existing definition for a recipe key is left untouched."""
    created = 0
    for recipe, spec in RECIPES.items():
        exists = await db.scalar(
            select(WorkflowDefinition).where(
                WorkflowDefinition.organization_id == actor.organization_id,
                WorkflowDefinition.recipe_key == recipe.value,
            )
        )
        if exists:
            continue
        steps = [
            {
                "step_key": step.key,
                "label": step.label,
                "kind": step.kind.value,
                "task_type": step.task_type.value if step.task_type else None,
                "query_template": step.query_template,
                "tools": list(step.tools),
            }
            for step in spec.steps
        ]
        await create_definition(
            db,
            actor,
            recipe_key=recipe.value,
            title=f"{spec.title} (built-in)",
            description=spec.description,
            steps=steps,
        )
        created += 1
    return created


async def run_workflow(
    db: AsyncSession,
    actor: ActorContext,
    definition_id: UUID,
    matter_id: UUID,
    *,
    output_language: str = "en",
    allow_remote: bool = False,
):
    """Compiles the definition into StepSpecs and runs it through the existing
    executor, recording the recipe key and bumping the run counters."""
    definition = await _org_definition(db, actor, definition_id)
    _validate_steps(
        [
            {
                "step_key": step.step_key,
                "kind": step.kind.value,
                "task_type": step.task_type,
                "tools": step.tools_json,
            }
            for step in definition.steps
            if step.enabled
        ]
    )
    steps = tuple(
        StepSpec(
            key=step.step_key,
            label=step.label,
            kind=AgentStepKind(step.kind.value),
            task_type=AITaskType(step.task_type) if step.task_type else None,
            query_template=step.query_template,
            tools=tuple(step.tools_json or ()),
        )
        for step in definition.steps
        if step.enabled
    )
    run = await agent_service.start_run(
        db,
        matter_id,
        AgentRecipe(definition.recipe_key),
        output_language=output_language,
        allow_remote=allow_remote,
        plan=None,
        steps_override=steps,
    )
    definition.run_count += 1
    definition.last_run_at = datetime.now(UTC)
    await db.commit()
    return run
