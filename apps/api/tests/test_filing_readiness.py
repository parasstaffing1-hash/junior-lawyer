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
from app.models.intelligence import FactType, MatterFact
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


async def _draft_with_body(db: AsyncSession, matter: Matter, body_en: str, section_key: str = "facts") -> LegalDraft:
    draft = LegalDraft(
        matter_id=matter.id,
        title="Draft",
        draft_type="application",
        status=LegalDraftStatus.DRAFT,
        language="en",
    )
    db.add(draft)
    await db.flush()
    db.add(
        LegalDraftSection(
            draft_id=draft.id,
            section_key=section_key,
            title_en="Facts",
            body_en=body_en,
            position=1,
        )
    )
    await db.commit()
    return draft


async def test_amount_check_compares_numbers_not_substrings(db) -> None:
    """A draft that writes a recorded amount in different formatting is
    consistent; one that omits the figure is flagged. The comparison must be
    numeric, so `100000` matches a recorded `₹ 1,00,000`."""
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    db.add(
        MatterFact(
            matter_id=matter.id,
            fact_key="principal",
            fact_type=FactType.MONEY,
            category="claim",
            label="Principal amount",
            value_text="₹ 1,00,000",
            normalized_value="100000",
        )
    )
    await db.commit()

    # Same figure, different formatting — must NOT be flagged.
    matching = await _draft_with_body(
        db, matter, "The defendant owes the plaintiff Rs. 100000 as principal."
    )
    report = await draft_verify.verify_draft(db, matching)
    assert not any(f["rule_code"] == "amount.recorded.missing" for f in report["findings"])

    # Figure absent from the draft — must be flagged.
    omitting = await _draft_with_body(db, matter, "The defendant owes the plaintiff the principal amount.")
    report = await draft_verify.verify_draft(db, omitting)
    assert any(f["rule_code"] == "amount.recorded.missing" for f in report["findings"])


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


async def test_amount_in_draft_without_a_recorded_fact_is_flagged(db) -> None:
    """The dangerous direction: a figure the draft asserts that nothing on the
    file backs. A number a court reads as pleaded must trace to a recorded
    fact, so this is a high finding, not a medium one."""
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    db.add(
        MatterFact(
            matter_id=matter.id,
            fact_key="principal",
            fact_type=FactType.MONEY,
            category="claim",
            label="Principal amount",
            value_text="₹ 1,00,000",
            normalized_value="100000",
        )
    )
    await db.commit()

    unbacked = await _draft_with_body(
        db,
        matter,
        "The defendant owes Rs. 100000 as principal and ₹ 5,00,000 as damages.",
    )
    report = await draft_verify.verify_draft(db, unbacked)
    findings = [f for f in report["findings"] if f["rule_code"] == "amount.draft.unbacked"]
    assert findings, "an amount with no recorded fact behind it must be flagged"
    assert any("500,000" in f["title"] for f in findings)
    assert all(f["level"] == "high" for f in findings)
    # The backed figure must not be flagged.
    assert not any("100,000" in f["title"] for f in findings)


async def test_section_numbers_and_years_are_not_mistaken_for_amounts(db) -> None:
    """A bare four-digit run in a pleading is usually a year or a section
    number. Without a currency marker it must not raise an amount finding."""
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    db.add(
        MatterFact(
            matter_id=matter.id,
            fact_key="principal",
            fact_type=FactType.MONEY,
            category="claim",
            label="Principal amount",
            value_text="₹ 1,00,000",
            normalized_value="100000",
        )
    )
    await db.commit()

    draft = await _draft_with_body(
        db,
        matter,
        "Under section 138 of the Negotiable Instruments Act, 1881, as amended in 2018, "
        "the plaintiff claims Rs. 100000.",
    )
    report = await draft_verify.verify_draft(db, draft)
    findings = [f for f in report["findings"] if f["rule_code"] == "amount.draft.unbacked"]
    assert not findings, f"years/section numbers must not be flagged as amounts: {findings}"
