"""Practice copilot: grounded answer, typed action proposals, and the gate.

The copilot answers from the record (or a model, when one is configured and
opted in) and proposes actions that wait on the same approval gate as every
other agent action. With AI off — the only state tests run in — the answer is
a deterministic digest and the proposals are deterministic intent matches.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.actions import AgentActionStatus, AgentActionType
from app.models.agent import AgentRun, AgentRunStatus
from app.models.matter import Matter
from app.models.crm import TimeEntry
from app.models.operations import WorkflowTask
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.agent import actions as actions_service
from app.services.copilot import service as copilot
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
    organization = Organization(name="Copilot Chambers", slug="copilot-chambers")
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


async def make_matter(db: AsyncSession, actor: ActorContext) -> Matter:
    matter = Matter(
        title="Suit for recovery", jurisdiction="India", organization_id=actor.organization_id
    )
    db.add(matter)
    await db.commit()
    await db.refresh(matter)
    return matter


async def test_plain_question_answers_from_record(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(db, matter_id=matter.id, message="Where does this matter stand?")
    assert result["mode"] == "deterministic"
    assert "Suit for recovery" in result["answer"]
    assert "No AI provider was configured" in result["answer"]
    assert result["proposed_actions"] == []
    assert result["ai_run_id"] is None

    run = await db.get(AgentRun, result["run_id"])
    assert run is not None
    assert run.recipe == "copilot"
    assert run.status == AgentRunStatus.AWAITING_APPROVAL
    assert not run.ai_available


async def test_reminder_proposes_create_task(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(db, matter_id=matter.id, message="Remind me to file the reply on 2026-09-01")
    assert len(result["proposed_actions"]) == 1
    proposal = result["proposed_actions"][0]
    assert proposal["action_type"] == AgentActionType.CREATE_TASK
    assert proposal["status"] == "pending"

    rows = await actions_service.list_actions(db, result["run_id"])
    assert len(rows) == 1
    assert rows[0].payload_json["due_at"].startswith("2026-09-01")


async def test_deadline_question_proposes_add_deadline(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(
        db, matter_id=matter.id, message="When is the limitation deadline for this matter?"
    )
    # A deadline question without a named date proposes nothing — recording a
    # date the lawyer never gave would invent the file.
    assert result["proposed_actions"] == []

    result = await copilot.chat(
        db, matter_id=matter.id, message="The limitation period expires 31/12/2026 — file by then"
    )
    assert len(result["proposed_actions"]) == 1
    assert result["proposed_actions"][0]["action_type"] == AgentActionType.ADD_DEADLINE


async def test_client_update_proposes_draft(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(
        db, matter_id=matter.id, message="Please update the client on the next hearing date"
    )
    assert len(result["proposed_actions"]) == 1
    assert result["proposed_actions"][0]["action_type"] == AgentActionType.DRAFT_CLIENT_UPDATE


async def test_approved_proposal_executes_through_the_gate(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(db, matter_id=matter.id, message="Create a task to draft the plaint")
    assert len(result["proposed_actions"]) == 1
    action_id = result["proposed_actions"][0]["id"]

    # Nothing has run yet.
    task_rows = (
        await db.scalars(select(WorkflowTask).where(WorkflowTask.matter_id == matter.id))
    ).all()
    assert list(task_rows) == []

    action = await actions_service.approve_and_execute(
        db, actor, action_id, approved=True, notes="approved by test"
    )
    assert action.status == AgentActionStatus.EXECUTED

    task_rows = (
        await db.scalars(select(WorkflowTask).where(WorkflowTask.matter_id == matter.id))
    ).all()
    assert len(task_rows) == 1
    assert "plaint" in task_rows[0].title.casefold()

    # The run row survived as the approval container.
    run = await db.get(AgentRun, result["run_id"])
    assert run.status == AgentRunStatus.AWAITING_APPROVAL


async def test_rejected_proposal_changes_nothing(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(db, matter_id=matter.id, message="Remind me to file the affidavit")
    action_id = result["proposed_actions"][0]["id"]
    action = await actions_service.approve_and_execute(
        db, actor, action_id, approved=False, notes="not needed"
    )
    assert action.status == AgentActionStatus.REJECTED
    task_rows = (
        await db.scalars(select(WorkflowTask).where(WorkflowTask.matter_id == matter.id))
    ).all()
    assert list(task_rows) == []


async def test_time_entry_proposal_and_approval(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    result = await copilot.chat(
        db, matter_id=matter.id, message="Log 45 minutes of work on this matter today"
    )
    assert len(result["proposed_actions"]) == 1
    proposal = result["proposed_actions"][0]
    assert proposal["action_type"] == AgentActionType.LOG_TIME

    rows = await actions_service.list_actions(db, result["run_id"])
    assert rows[0].payload_json["minutes"] == 45

    action = await actions_service.approve_and_execute(
        db, actor, proposal["id"], approved=True, notes="approved"
    )
    assert action.status == AgentActionStatus.EXECUTED

    entries = (await db.scalars(select(TimeEntry).where(TimeEntry.matter_id == matter.id))).all()
    assert len(entries) == 1
    assert entries[0].minutes == 45
    assert "this matter" in entries[0].narrative


async def test_parse_dates_helper() -> None:
    from datetime import date

    assert copilot._parse_dates("on 2026-09-01") == [date(2026, 9, 1)]
    assert copilot._parse_dates("by 31/12/2026") == [date(2026, 12, 31)]
    assert copilot._parse_dates("in 3 days") == [date.today() + __import__("datetime").timedelta(days=3)]
