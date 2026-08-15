"""Witness examination planning.

The planner must be deterministic: every question traces to a recorded
statement, a linked evidence item, or a recorded contradiction. With an empty
file it must still produce a usable foundation plan — and never invent facts.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.evidence import (
    EvidenceItem,
    EvidenceWitness,
    EvidenceWitnessLink,
    ExaminationPhase,
)
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.evidence import examination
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


async def make_witness(db: AsyncSession, actor: ActorContext) -> EvidenceWitness:
    matter = Matter(title="Cheque dishonour", jurisdiction="India", organization_id=actor.organization_id)
    db.add(matter)
    await db.flush()
    witness = EvidenceWitness(
        matter_id=matter.id, name="Ramesh Kumar", normalized_name="ramesh kumar", kind="fact"
    )
    db.add(witness)
    await db.flush()
    item = EvidenceItem(matter_id=matter.id, title="Cheque and return memo")
    db.add(item)
    await db.flush()
    db.add(
        EvidenceWitnessLink(
            matter_id=matter.id,
            witness_id=witness.id,
            evidence_item_id=item.id,
            relationship="signatory",
        )
    )
    await db.commit()
    return witness


async def test_cross_phase_produces_document_confrontation(db, monkeypatch) -> None:
    actor = await make_actor(db)
    witness = await make_witness(db, actor)

    plan = await examination.build_examination_plan(db, actor, witness.id, phase="cross")

    assert plan["phase"] == "cross"
    assert plan["question_count"] > 0
    cross = [q for q in plan["questions"] if q["phase"] == "cross"]
    assert cross
    # The linked evidence item is confronted, with the item id carried through.
    assert any(q["confront_document_id"] is not None for q in cross)
    # Every question carries a purpose and follow-ups — a junior can run with it.
    assert all(q["purpose"] for q in cross)
    assert all(q["follow_ups"] for q in cross)


async def test_all_phases_cover_the_statutory_triad(db, monkeypatch) -> None:
    actor = await make_actor(db)
    witness = await make_witness(db, actor)

    plan = await examination.build_examination_plan(db, actor, witness.id, phase="all")

    assert plan["phases_covered"] == [
        ExaminationPhase.EXAMINATION_IN_CHIEF.value,
        ExaminationPhase.CROSS.value,
        ExaminationPhase.RE_EXAMINATION.value,
    ]
    assert plan["witness_name"] == "Ramesh Kumar"
    assert plan["documents_to_confront"]


async def test_phase_filter_returns_only_that_phase(db, monkeypatch) -> None:
    actor = await make_actor(db)
    witness = await make_witness(db, actor)

    plan = await examination.build_examination_plan(
        db, actor, witness.id, phase=ExaminationPhase.RE_EXAMINATION
    )
    assert plan["phases_covered"] == [ExaminationPhase.RE_EXAMINATION.value]
    assert all(q["phase"] == "re-examination" for q in plan["questions"])
