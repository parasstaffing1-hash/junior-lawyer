"""Agent actions: the approve-before-execute gate.

The core property: a proposal never touches another service, and a rejected
proposal records the decision without side effects. Only approval runs the
handler.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.actions import AgentActionStatus, AgentActionType
from app.models.agent import AgentRecipe, AgentRun, AgentRunStatus, AgentStep
from app.models.matter import Matter
from app.models.procedure import MatterDeadline
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.agent import actions as actions_service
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


async def make_run(db: AsyncSession, actor: ActorContext) -> AgentRun:
    matter = Matter(title="Cheque dishonour", jurisdiction="India", organization_id=actor.organization_id)
    db.add(matter)
    await db.flush()
    run = AgentRun(
        matter_id=matter.id,
        recipe=AgentRecipe.HEARING_PREP,
        title="Hearing prep",
        status=AgentRunStatus.AWAITING_APPROVAL,
    )
    db.add(run)
    await db.flush()
    step = AgentStep(run_id=run.id, ordinal=0, step_key="limitation", label="Limitation", kind="deterministic", status="completed")
    db.add(step)
    await db.commit()
    return run


async def test_rejected_action_executes_nothing(db, monkeypatch) -> None:
    actor = await make_actor(db)
    run = await make_run(db, actor)

    action = await actions_service.propose_action(
        db,
        run=run,
        step_id=None,
        action_type=AgentActionType.ADD_DEADLINE,
        title="Add limitation deadline",
        rationale="Hearing prep found an approaching deadline",
        payload={"title": "Reply due", "trigger_date": "2026-08-15", "offset_days": 30},
        proposed_by="agent",
    )
    assert action.status is AgentActionStatus.PENDING

    decided = await actions_service.approve_and_execute(
        db, actor, action.id, approved=False, notes="Already on the calendar"
    )
    assert decided.status is AgentActionStatus.REJECTED
    assert decided.executed_at is None

    # No deadline row was created — the gate held.
    count = await db.scalar(__import__("sqlalchemy").select(__import__("sqlalchemy").func.count(MatterDeadline.id)))
    assert count == 0


async def test_approved_deadline_action_creates_the_row(db, monkeypatch) -> None:
    actor = await make_actor(db)
    run = await make_run(db, actor)

    action = await actions_service.propose_action(
        db,
        run=run,
        step_id=None,
        action_type=AgentActionType.ADD_DEADLINE,
        title="Add limitation deadline",
        rationale="Hearing prep found an approaching deadline",
        payload={"title": "Reply due", "trigger_date": "2026-08-15", "offset_days": 30},
        proposed_by="agent",
    )
    decided = await actions_service.approve_and_execute(db, actor, action.id, approved=True)

    assert decided.status is AgentActionStatus.EXECUTED
    assert decided.approved_by == "Example Lawyer"
    assert decided.executed_at is not None
    assert decided.result_json.get("deadline_id")

    count = await db.scalar(__import__("sqlalchemy").select(__import__("sqlalchemy").func.count(MatterDeadline.id)))
    assert count == 1


async def test_failed_handler_rolls_back_partial_writes_and_records_the_decision(db, monkeypatch) -> None:
    """A handler that writes a row and then fails must not leave the partial
    write behind: the file must not show work that the action records as
    failed, and the approval decision itself must still be recorded."""
    actor = await make_actor(db)
    run = await make_run(db, actor)

    async def _failing_handler(db_session, _actor, _action):
        # Partial write before the failure — exactly the class of bug the
        # rollback in approve_and_execute exists to discard.
        db_session.add(Matter(title="Partial write must not survive", jurisdiction="India"))
        await db_session.flush()
        raise RuntimeError("simulated handler failure")

    monkeypatch.setitem(
        actions_service._HANDLERS, AgentActionType.ADD_DEADLINE, _failing_handler  # noqa: SLF001
    )

    action = await actions_service.propose_action(
        db,
        run=run,
        step_id=None,
        action_type=AgentActionType.ADD_DEADLINE,
        title="Add limitation deadline",
        rationale="Will fail",
        payload={"title": "Reply due", "trigger_date": "2026-08-15", "offset_days": 30},
        proposed_by="agent",
    )
    decided = await actions_service.approve_and_execute(db, actor, action.id, approved=True)

    assert decided.status is AgentActionStatus.FAILED
    assert "simulated handler failure" in (decided.error_message or "")
    assert decided.result_json == {"ok": False}
    # The human decision is recorded even though execution failed.
    assert decided.approved_by == "Example Lawyer"
    assert decided.approved_at is not None
    assert decided.executed_at is not None

    # The handler's partial write was rolled back: only the fixture matter remains.
    count = await db.scalar(__import__("sqlalchemy").select(__import__("sqlalchemy").func.count(Matter.id)))
    assert count == 1
