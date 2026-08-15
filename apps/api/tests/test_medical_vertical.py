"""Medical vertical: classification, extraction, gaps, and damages.

The vertical is a ledger problem — every derived figure must trace to a
recorded row or a statutory formula, and nothing may be invented.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.medical import DamagesCategory, GapSeverity, MedicalRecordKind
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.medical import service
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


async def make_matter(db: AsyncSession, actor: ActorContext) -> Matter:
    matter = Matter(
        title="MACT claim — road accident",
        jurisdiction="India",
        organization_id=actor.organization_id,
    )
    db.add(matter)
    await db.commit()
    await db.refresh(matter)
    return matter


def test_classifier():
    assert service.classify_record("Discharge summary — Apollo Hospital") == MedicalRecordKind.DISCHARGE_SUMMARY
    assert service.classify_record("Prescription: Tab. Paracetamol 500mg") == MedicalRecordKind.PRESCRIPTION
    assert service.classify_record("Bill — Rs. 45,000 for surgery") == MedicalRecordKind.BILL
    assert service.classify_record("MRI of the right knee joint") == MedicalRecordKind.IMAGING
    assert service.classify_record("Unrelated note") == MedicalRecordKind.OTHER


def test_multiplier_table():
    assert service.multiplier_for_age(15) == 15
    assert service.multiplier_for_age(20) == 18
    assert service.multiplier_for_age(28) == 17
    assert service.multiplier_for_age(45) == 14
    assert service.multiplier_for_age(70) == 5


async def test_extract_bill_posts_ledger_and_chronology(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    record = await service.extract_record(
        db,
        actor,
        matter.id,
        text="City Hospital — Bill dated 12/03/2026. Rs. 45,000. ICU charges and surgery.",
        record_type=MedicalRecordKind.BILL,
    )

    assert record.record_type == MedicalRecordKind.BILL
    assert record.total_cost == Decimal("45000")
    assert record.service_date == date(2026, 3, 12)

    ledger = await service.list_ledger(db, actor, matter.id)
    assert len(ledger) == 1
    assert ledger[0].category == DamagesCategory.MEDICAL_COST
    assert ledger[0].source_record_id == record.id
    assert ledger[0].verified is False  # the lawyer must confirm before it is claimed

    chronology = await service.build_chronology(db, actor, matter.id)
    assert len(chronology) == 1
    assert chronology[0].record_id == record.id


async def test_gap_detection_flags_missing_period(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    await service.extract_record(
        db, actor, matter.id, text="Bill 01/01/2026 Rs. 5,000", record_type=MedicalRecordKind.BILL
    )
    await service.extract_record(
        db,
        actor,
        matter.id,
        text="Discharge summary — admitted 01/01/2026 discharged 05/01/2026, fracture left femur",
        record_type=MedicalRecordKind.DISCHARGE_SUMMARY,
    )
    # A third record far in the future creates a long quiet interval.
    await service.extract_record(
        db, actor, matter.id, text="Follow-up bill 01/06/2026 Rs. 2,000", record_type=MedicalRecordKind.BILL
    )

    gaps = await service.detect_gaps(db, actor, matter.id, max_quiet_days=60)
    titles = [g.title for g in gaps]
    assert any("No record between" in t for t in titles)
    assert any(g.severity == GapSeverity.WARNING for g in gaps)


async def test_damages_uses_statutory_multiplier(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    await service.extract_record(
        db, actor, matter.id, text="Bill Rs. 1,00,000", record_type=MedicalRecordKind.BILL
    )

    result = await service.compute_damages(
        db,
        actor,
        matter.id,
        victim_age=30,
        monthly_income=Decimal("30000"),
        disability_percent=40,
        pain_and_suffering=Decimal("50000"),
    )

    # Multiplier for age 30 is 17; 30000*12*17*0.4 = 2,448,000.
    assert result["multiplier"] == 17
    items = {i["category"]: i for i in result["items"]}
    assert items[DamagesCategory.LOST_INCOME.value]["amount"] == "2448000"
    assert items[DamagesCategory.MEDICAL_COST.value]["amount"] == "100000"
    assert Decimal(result["grand_total"]) == Decimal("2598000")
    assert result["disclaimer"]
