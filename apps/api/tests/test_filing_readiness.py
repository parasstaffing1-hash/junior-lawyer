"""Filing readiness and the draft trust score.

The readiness engine must be deterministic: same file in, same score out, and
blocking items must actually correspond to missing prerequisites. The trust
score must be reproducible and land in 0..100.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.drafting import LegalDraft, LegalDraftSection, LegalDraftStatus
from app.models.filing import FilingPackage, FilingPackageStatus
from app.models.matter import Matter, MatterParty, PartyRole
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.drafting import readiness
from app.services.drafting import verify as draft_verify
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
        title="Cheque dishonour",
        jurisdiction="India",
        court_name="Additional Chief Judicial Magistrate",
        organization_id=actor.organization_id,
    )
    db.add(matter)
    await db.flush()
    db.add_all(
        [
            MatterParty(matter_id=matter.id, role=PartyRole.CLIENT, name="Ramesh Kumar", normalized_name="ramesh kumar"),
            MatterParty(matter_id=matter.id, role=PartyRole.OPPOSING, name="Verma Traders", normalized_name="verma traders"),
        ]
    )
    await db.commit()
    return matter


async def test_empty_package_is_not_ready(db, monkeypatch) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    package = FilingPackage(
        matter_id=matter.id,
        title="Section 138 complaint",
        proceeding_type="criminal-complaint",
        status=FilingPackageStatus.DRAFT,
        metadata_json={"required_pleadings": ["complaint"]},
    )
    db.add(package)
    await db.flush()
    await readiness.seed_requirements(db, package, required_types=["complaint"])

    report = await readiness.evaluate_readiness(db, package, required_types=["complaint"])

    # The blocking set must include the checks that genuinely hold the filing.
    assert report["readiness_score"] < 1.0
    assert "parties" not in report["blocking"]  # both parties recorded
    assert "jurisdiction" not in report["blocking"]  # court recorded
    assert "pleadings" in report["blocking"]  # no complaint drafted
    # Every check ran and is explained.
    assert set(report["checks"]) == {"jurisdiction", "limitation", "parties", "pleadings", "annexures", "court_fee", "affidavit"}
    assert all("note" in value for value in report["checks"].values())


async def test_approved_draft_clears_the_pleadings_check(db, monkeypatch) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    draft = LegalDraft(
        matter_id=matter.id,
        title="Complaint draft",
        draft_type="petition",
        status=LegalDraftStatus.APPROVED,
        language="en",
        metadata_json={"required_pleadings": []},
    )
    db.add(draft)
    await db.commit()

    result = await readiness.check_pleadings(db, matter.id, ["complaint"])
    assert result["ok"] is True


async def test_trust_score_is_reproducible(db, monkeypatch) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    draft = LegalDraft(
        matter_id=matter.id,
        title="Complaint draft",
        draft_type="application",
        status=LegalDraftStatus.DRAFT,
        language="en",
    )
    db.add(draft)
    await db.flush()
    db.add(
        LegalDraftSection(
            draft_id=draft.id,
            section_key="court",
            title_en="Court & Cause Title",
            body_en="In the court of the Additional Chief Judicial Magistrate",
            position=1,
        )
    )
    db.add(
        LegalDraftSection(
            draft_id=draft.id,
            section_key="parties",
            title_en="Parties",
            body_en="Ramesh Kumar vs Verma Traders",
            position=2,
        )
    )
    db.add(
        LegalDraftSection(
            draft_id=draft.id,
            section_key="prayer",
            title_en="Prayer",
            body_en="It is prayed that the complaint be taken on file and the accused be summoned.",
            position=3,
        )
    )
    await db.commit()

    first = await draft_verify.verify_draft(db, draft)
    second = await draft_verify.verify_draft(db, draft)

    assert first["trust_score"] == second["trust_score"]
    assert 0 <= first["trust_score"] <= 100
    # Missing facts/grounds sections are flagged as high — that's the point.
    assert first["high_count"] >= 1
    assert any(f["rule_code"].startswith("missing.element") for f in first["findings"])
