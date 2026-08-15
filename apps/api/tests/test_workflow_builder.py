"""Workflow builder.

The critical property is validation: a firm's definition must be refused at
save time if it names an unknown step, leaves an AI step without a task type,
or puts a task type on a deterministic step. A valid definition must run
through the same executor as a built-in recipe.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.agent import AgentRunStatus, AgentStepStatus
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.agent import workflow as workflow_service
from app.services.security.context import ActorContext
from app.services.security.crypto import hash_password


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def make_actor(db: AsyncSession) -> ActorContext:
    organization = Organization(name="Example Chambers", slug="example-chambers")
    db.add(organization)
    await db.flush()
    user = SecurityUser(
        email="lawyer@example.com", display_name="Example Lawyer", password_hash=hash_password("x" * 14)
    )
    db.add(user)
    await db.flush()
    membership = OrganizationMembership(
        organization_id=organization.id, user_id=user.id, role=OrganizationRole.LAWYER
    )
    db.add(membership)
    await db.commit()
    return ActorContext(
        user_id=user.id,
        membership_id=membership.id,
        organization_id=organization.id,
        email=user.email,
        display_name=user.display_name,
        role=OrganizationRole.LAWYER,
        mfa_enrolled=False,
    )


def test_unknown_step_key_is_refused() -> None:
    with pytest.raises(HTTPException) as exc:
        workflow_service._validate_steps(
            [{"step_key": "not_a_real_step", "kind": "deterministic"}]
        )
    assert "unknown step key" in str(exc.value.detail)


def test_ai_step_without_task_type_is_refused() -> None:
    with pytest.raises(HTTPException) as exc:
        workflow_service._validate_steps(
            [{"step_key": "relevant_law", "kind": "ai", "task_type": None}]
        )
    assert "needs a task type" in str(exc.value.detail)


def test_deterministic_step_with_task_type_is_refused() -> None:
    with pytest.raises(HTTPException) as exc:
        workflow_service._validate_steps(
            [{"step_key": "limitation", "kind": "deterministic", "task_type": "matter_summary"}]
        )
    assert "cannot carry a task type" in str(exc.value.detail)


def test_unknown_tool_is_refused() -> None:
    with pytest.raises(HTTPException) as exc:
        workflow_service._validate_steps(
            [{"step_key": "hearing_note", "kind": "ai", "task_type": "matter_summary", "tools": ["nonsense_tool"]}]
        )
    assert "unknown tool" in str(exc.value.detail)


def test_dependency_cycle_is_refused() -> None:
    with pytest.raises(HTTPException) as exc:
        workflow_service._validate_steps(
            [
                {"step_key": "matter_brief", "kind": "deterministic", "depends_on": ["limitation"]},
                {"step_key": "limitation", "kind": "deterministic", "depends_on": ["matter_brief"]},
            ]
        )
    assert "cycle" in str(exc.value.detail)


async def test_valid_definition_runs_through_the_executor(db, monkeypatch) -> None:
    from app.core.config import settings as live_settings

    monkeypatch.setattr(live_settings, "ai_enabled", False)
    actor = await make_actor(db)
    matter = Matter(title="Cheque dishonour", jurisdiction="India", organization_id=actor.organization_id)
    db.add(matter)
    await db.commit()

    definition = await workflow_service.create_definition(
        db,
        actor,
        recipe_key="matter_checklist",
        title="Matter checklist",
        description="The basics, deterministically.",
        steps=[
            {"step_key": "matter_brief", "kind": "deterministic"},
            {"step_key": "limitation", "kind": "deterministic"},
            {"step_key": "latest_orders", "kind": "deterministic"},
        ],
    )
    assert definition.version == 1

    run = await workflow_service.run_workflow(db, actor, definition.id, matter.id)
    assert run.status is AgentRunStatus.AWAITING_APPROVAL
    assert [step.step_key for step in run.steps] == ["matter_brief", "limitation", "latest_orders"]
    assert all(step.status is AgentStepStatus.COMPLETED for step in run.steps)
    assert definition.run_count == 1


async def test_builtin_seed_is_idempotent(db) -> None:
    actor = await make_actor(db)
    first = await workflow_service.seed_builtin_workflows(db, actor)
    second = await workflow_service.seed_builtin_workflows(db, actor)
    assert first >= 2  # hearing prep + attack my case
    assert second == 0
