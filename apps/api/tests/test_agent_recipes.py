"""Agent recipes: the named step sequences the executor runs.

Two things matter here. First, a recipe is deterministic-first — the spine
runs with AI switched off entirely. Second, an AI step is *skipped*, not
failed, when no provider is configured, so a report missing its AI half says
so rather than reading as complete.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model for metadata
from app.models.agent import AgentRecipe, AgentRunStatus, AgentStepKind, AgentStepStatus
from app.models.evidence import EvidenceItem, EvidenceIssueLink, EvidenceLinkType, EvidenceStrength, LitigationIssue
from app.models.matter import Matter
from app.models.security import (
    Organization,
    OrganizationMembership,
    OrganizationRole,
    SecurityUser,
)
from app.services.agent import service as agent_service
from app.services.agent.recipes import get_recipe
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


async def make_weak_matter(db: AsyncSession, actor: ActorContext) -> Matter:
    """A matter with one issue that stands unsupported — a sitting duck."""
    matter = Matter(title="Cheque dishonour", jurisdiction="India", organization_id=actor.organization_id)
    db.add(matter)
    await db.flush()
    issue = LitigationIssue(matter_id=matter.id, code="lim", title="Limitation")
    item = EvidenceItem(matter_id=matter.id, title="Opponent's note", strength=EvidenceStrength.HIGH)
    db.add_all([issue, item])
    await db.flush()
    db.add(
        EvidenceIssueLink(
            matter_id=matter.id,
            evidence_item_id=item.id,
            issue_id=issue.id,
            link_type=EvidenceLinkType.CONTRADICTS,
            confidence=1.0,
        )
    )
    await db.commit()
    return matter


def test_all_recipes_are_registered_and_described() -> None:
    listed = {item["recipe"]: item for item in agent_service.list_recipes()}
    assert set(listed) == {
        AgentRecipe.HEARING_PREP,
        AgentRecipe.ATTACK_MY_CASE,
        AgentRecipe.MATTER_REVIEW,
        AgentRecipe.MACT_RECOVERY,
    }

    attack = listed[AgentRecipe.ATTACK_MY_CASE]
    # Spine (3 deterministic) + adverse authorities + counterarguments + attack
    # note + authorities bundle.
    assert attack["step_count"] == 7
    assert attack["deterministic_step_count"] == 4

    review = listed[AgentRecipe.MATTER_REVIEW]
    assert review["step_count"] == 12
    assert review["deterministic_step_count"] == 9


def test_the_attack_recipe_leads_with_the_deterministic_spine() -> None:
    spec = get_recipe(AgentRecipe.ATTACK_MY_CASE)
    kinds = [step.kind for step in spec.steps]
    assert kinds[:3] == [AgentStepKind.DETERMINISTIC] * 3
    assert [step.key for step in spec.steps[:3]] == ["matter_brief", "limitation", "standing"]
    # The AI half reuses the existing counterargument engine, plus the adverse-
    # authorities research step that feeds it.
    keys = [step.key for step in spec.steps]
    assert keys[3] == "adverse_authorities"
    assert spec.steps[4].task_type.value == "counterargument"
    assert spec.steps[5].tools == ("limitation_period", "legal_deadline", "claim_interest", "court_fee")
    # The bundle closes the recipe deterministically: what we can defend with.
    assert keys[-1] == "authorities_bundle"


async def test_an_attack_run_works_with_no_provider_and_says_so(db: AsyncSession, monkeypatch) -> None:
    """AI off is a report with its AI half honestly missing, not a crash."""
    # Whatever this machine's .env says, this run must see no provider at all.
    from app.core.config import settings as live_settings

    monkeypatch.setattr(live_settings, "ai_enabled", False)
    monkeypatch.setattr(live_settings, "ai_local_enabled", False)
    monkeypatch.setattr(live_settings, "ai_remote_enabled", False)
    monkeypatch.setattr(live_settings, "ai_remote_api_key", None)

    actor = await make_actor(db)
    matter = await make_weak_matter(db, actor)

    run = await agent_service.start_run(db, matter.id, AgentRecipe.ATTACK_MY_CASE)

    assert run.status is AgentRunStatus.AWAITING_APPROVAL
    assert run.ai_available is False
    by_key = {step.step_key: step for step in run.steps}

    # The deterministic spine ran and found the sitting duck.
    standing = by_key["standing"]
    assert standing.status is AgentStepStatus.COMPLETED
    assert standing.output_json["weak_issue_count"] == 1
    assert standing.output_json["weak_issues"][0]["code"] == "lim"

    # The AI half was skipped with a reason a lawyer can read.
    for key in ("adverse_authorities", "counterarguments", "attack_note"):
        assert by_key[key].status is AgentStepStatus.SKIPPED
        assert "No AI provider is configured" in by_key[key].note

    # The deterministic authorities bundle still runs with AI off.
    assert by_key["authorities_bundle"].status is AgentStepStatus.COMPLETED


async def test_planning_mode_validates_against_the_catalogue(db: AsyncSession, monkeypatch) -> None:
    """A planned run accepts only step keys the catalogue knows, and executes
    them in the proposed order."""
    from app.core.config import settings as live_settings

    monkeypatch.setattr(live_settings, "ai_enabled", False)
    actor = await make_actor(db)
    matter = await make_weak_matter(db, actor)

    with pytest.raises(Exception):
        await agent_service.start_run(
            db, matter.id, AgentRecipe.PLANNED, plan=["not_a_step"]
        )

    run = await agent_service.start_run(
        db, matter.id, AgentRecipe.PLANNED, plan=["matter_brief", "limitation"]
    )
    assert run.status is AgentRunStatus.AWAITING_APPROVAL
    assert run.plan_json == ["matter_brief", "limitation"]
    assert [step.step_key for step in run.steps] == ["matter_brief", "limitation"]
    assert all(step.status is AgentStepStatus.COMPLETED for step in run.steps)

    # The deterministic fallback planner always proposes a valid plan.
    proposal = await agent_service.propose_plan(db, matter.id, "Is the claim still alive?")
    assert proposal["proposed_by"] == "deterministic-fallback"
    assert proposal["plan"]
    assert all(key in agent_service.STEP_CATALOGUE_BY_KEY for key in proposal["plan"])  # type: ignore[attr-defined]
