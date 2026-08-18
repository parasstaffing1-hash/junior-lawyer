"""The citator makes claims about precedent, so its failure modes are graded.

Missing a treatment costs a search. Asserting a wrong one costs the argument.
These tests hold the line on the second: patterns fire only on unambiguous
phrasing, a paragraph discussing several authorities does not tar them all
alike, and a lawyer's ruling is never overwritten by a later machine run.
"""
from __future__ import annotations

from datetime import date

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.citator import AuthorityHealth, TreatmentKind, TreatmentSource
from app.models.legal_corpus import (
    CitationResolutionStatus,
    CourtLevel,
    Judgment,
    JudgmentCitation,
    JudgmentParagraph,
    LegalSource,
    LegalSourceKind,
)
from app.models.security import (
    Organization,
    OrganizationMembership,
    OrganizationRole,
    SecurityUser,
)
from app.services.citator import service
from app.services.citator.extract import extract_treatment, split_sentences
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
        email="lawyer@example.com",
        display_name="Example Lawyer",
        password_hash=hash_password("x" * 14),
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
        organization_id=organization.id,
        membership_id=membership.id,
        role=OrganizationRole.LAWYER,
        display_name=user.display_name,
        email=user.email,
        mfa_enrolled=False,
    )


async def make_source(db: AsyncSession) -> LegalSource:
    source = LegalSource(
        code="sci",
        name="Supreme Court of India",
        kind=LegalSourceKind.SUPREME_COURT,
        official=True,
        enabled=True,
    )
    db.add(source)
    await db.flush()
    return source


async def make_judgment(
    db: AsyncSession, source: LegalSource, title: str, *, decided: date | None = None
) -> Judgment:
    judgment = Judgment(
        source_id=source.id,
        external_id=title.replace(" ", "-").casefold(),
        case_title=title,
        court_name="Supreme Court of India",
        court_level=CourtLevel.SUPREME_COURT,
        decision_date=decided or date(2021, 1, 1),
    )
    db.add(judgment)
    await db.flush()
    return judgment


async def cite(
    db: AsyncSession, citing: Judgment, cited: Judgment, paragraph_text: str, raw_citation: str
) -> JudgmentCitation:
    paragraph = JudgmentParagraph(
        judgment_id=citing.id, paragraph_number="14", position=1, text=paragraph_text
    )
    db.add(paragraph)
    await db.flush()
    citation = JudgmentCitation(
        citing_judgment_id=citing.id,
        paragraph_id=paragraph.id,
        cited_judgment_id=cited.id,
        raw_citation=raw_citation,
        normalized_citation=raw_citation.casefold(),
        status=CitationResolutionStatus.RESOLVED,
    )
    db.add(citation)
    await db.flush()
    return citation


# --- extraction -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The decision in Ramesh v. State is hereby overruled.", TreatmentKind.OVERRULED),
        ("Ramesh v. State is no longer good law.", TreatmentKind.OVERRULED),
        ("We are not inclined to follow Ramesh v. State.", TreatmentKind.NOT_FOLLOWED),
        ("The correctness of Ramesh v. State has been doubted.", TreatmentKind.DOUBTED),
        ("Ramesh v. State is distinguishable on the facts.", TreatmentKind.DISTINGUISHED),
        ("We respectfully follow Ramesh v. State.", TreatmentKind.FOLLOWED),
        ("The view in Ramesh v. State is approved.", TreatmentKind.APPROVED),
        ("Reliance is placed upon Ramesh v. State.", TreatmentKind.RELIED_ON),
    ],
)
def test_unambiguous_phrasing_is_read_correctly(text: str, expected: TreatmentKind) -> None:
    reading = extract_treatment(text, citation_text="Ramesh v. State")
    assert reading.treatment is expected
    assert reading.evidence_quote, "a treatment must carry the sentence it was read from"
    assert reading.rule_code


@pytest.mark.parametrize(
    "text",
    [
        "See also Ramesh v. State.",
        "The appellant cited Ramesh v. State in written submissions.",
        "Learned counsel for the appellant relied on Ramesh v. State.",
        "Reference was made to Ramesh v. State during arguments.",
    ],
)
def test_mere_mention_claims_nothing(text: str) -> None:
    """A case being referred to says nothing about its standing. Counsel's
    reliance in particular is argument, not judicial treatment — recording it
    as positive would inflate the citator with what parties argued."""
    reading = extract_treatment(text, citation_text="Ramesh v. State")
    assert reading.treatment is TreatmentKind.CITED
    assert reading.rule_code is None


def test_each_authority_gets_its_own_treatment() -> None:
    """The failure this prevents: one paragraph, three authorities, and the
    most severe treatment smeared across all of them."""
    paragraph = (
        "We follow Sharma v. Union of India. "
        "Ramesh v. State is distinguishable on the facts. "
        "The correctness of Gupta v. Bank has been doubted."
    )
    assert extract_treatment(paragraph, citation_text="Sharma v. Union of India").treatment is (
        TreatmentKind.FOLLOWED
    )
    assert extract_treatment(paragraph, citation_text="Ramesh v. State").treatment is (
        TreatmentKind.DISTINGUISHED
    )
    assert extract_treatment(paragraph, citation_text="Gupta v. Bank").treatment is (
        TreatmentKind.DOUBTED
    )


def test_unlocatable_citation_does_not_inherit_a_neighbours_treatment() -> None:
    paragraph = "We follow Sharma v. Union of India. Ramesh v. State is distinguishable."
    reading = extract_treatment(paragraph, citation_text="Some Case Not In This Text")
    assert reading.treatment is TreatmentKind.CITED


def test_case_names_are_not_split_at_v() -> None:
    """'Ramesh v. State' must stay one sentence, or the treatment phrase lands
    in a different sentence from the citation and is silently suppressed."""
    sentences = split_sentences("The correctness of Ramesh v. State has been doubted. It is so.")
    assert sentences[0] == "The correctness of Ramesh v. State has been doubted."
    assert len(sentences) == 2

    initials = split_sentences("A. M. Khanwilkar, J. relied on Ramesh v. State.")
    assert len(initials) == 1


# --- persistence and rollup -------------------------------------------------


async def test_extraction_records_evidence_and_sets_health(db) -> None:
    await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State", decided=date(2015, 5, 1))
    citing = await make_judgment(db, source, "Later Bench v Ramesh", decided=date(2022, 8, 9))
    await cite(
        db,
        citing,
        cited,
        "The decision in Ramesh v. State is hereby overruled.",
        "Ramesh v. State",
    )
    await db.commit()

    result = await service.extract_for_judgment(db, citing.id)
    assert result["treatments_created"] == 1

    history = await service.treatment_history(db, cited.id)
    assert len(history) == 1
    assert history[0]["treatment"] == "overruled"
    assert history[0]["paragraph_number"] == "14"
    assert "hereby overruled" in history[0]["evidence_quote"]
    assert history[0]["verified"] is False, "machine output starts unverified"

    health = await service.authority_health(db, cited.id)
    assert health["health"] == AuthorityHealth.OVERRULED.value
    assert health["unverified_count"] == 1


async def test_uncited_judgment_is_unknown_not_good(db) -> None:
    """Silence is not approval. Reporting an unexamined authority as healthy
    is the one failure that would actively mislead."""
    await make_actor(db)
    source = await make_source(db)
    lonely = await make_judgment(db, source, "Nobody v Cites This")
    await db.commit()

    health = await service.authority_health(db, lonely.id)
    assert health["health"] == AuthorityHealth.UNKNOWN.value
    assert "absence of evidence" in health["summary"]


async def test_one_overruling_outweighs_many_followings(db) -> None:
    await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State")
    for index in range(3):
        follower = await make_judgment(db, source, f"Follower {index} v Ramesh")
        await cite(db, follower, cited, "We respectfully follow Ramesh v. State.", "Ramesh v. State")
        await db.commit()
        await service.extract_for_judgment(db, follower.id)

    assert (await service.authority_health(db, cited.id))["health"] == AuthorityHealth.GOOD.value

    overruler = await make_judgment(db, source, "Larger Bench v Ramesh")
    await cite(db, overruler, cited, "Ramesh v. State is hereby overruled.", "Ramesh v. State")
    await db.commit()
    await service.extract_for_judgment(db, overruler.id)

    health = await service.authority_health(db, cited.id)
    assert health["health"] == AuthorityHealth.OVERRULED.value
    assert health["positive_count"] == 3, "the followings are still recorded, just outweighed"


async def test_lawyer_ruling_survives_re_extraction(db) -> None:
    """The core guarantee: a lawyer's correction is not undone by the next run."""
    actor = await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State")
    citing = await make_judgment(db, source, "Later v Ramesh")
    await cite(
        db, citing, cited, "Ramesh v. State is distinguishable on the facts.", "Ramesh v. State"
    )
    await db.commit()

    await service.extract_for_judgment(db, citing.id)
    history = await service.treatment_history(db, cited.id)
    treatment_id = history[0]["treatment_id"]

    # The lawyer disagrees: it was explained, not distinguished.
    import uuid

    await service.review_treatment(
        db,
        actor,
        uuid.UUID(treatment_id),
        accepted=True,
        corrected_treatment=TreatmentKind.EXPLAINED,
        note="The bench explained the ratio; it did not distinguish it.",
    )

    # Re-running extraction must not revert the correction.
    result = await service.extract_for_judgment(db, citing.id)
    assert result["left_to_lawyer"] == 1

    history = await service.treatment_history(db, cited.id)
    assert history[0]["treatment"] == "explained"
    assert history[0]["verified"] is True
    assert history[0]["verified_by"] == "Example Lawyer"
    assert history[0]["source"] == TreatmentSource.MANUAL.value


async def test_rejected_treatment_is_not_re_derived_and_stops_counting(db) -> None:
    actor = await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State")
    citing = await make_judgment(db, source, "Later v Ramesh")
    await cite(db, citing, cited, "Ramesh v. State is hereby overruled.", "Ramesh v. State")
    await db.commit()

    await service.extract_for_judgment(db, citing.id)
    history = await service.treatment_history(db, cited.id)

    import uuid

    await service.review_treatment(
        db,
        actor,
        uuid.UUID(history[0]["treatment_id"]),
        accepted=False,
        note="Misread — the overruling was of a different case discussed nearby.",
    )

    # The rejected treatment no longer counts toward standing.
    health = await service.authority_health(db, cited.id)
    assert health["treatment_count"] == 0
    assert health["health"] == AuthorityHealth.UNKNOWN.value

    # And re-extraction leaves the rejection alone rather than re-deriving it.
    result = await service.extract_for_judgment(db, citing.id)
    assert result["left_to_lawyer"] == 1
    assert (await service.authority_health(db, cited.id))["treatment_count"] == 0


async def test_extraction_is_idempotent(db) -> None:
    await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State")
    citing = await make_judgment(db, source, "Later v Ramesh")
    await cite(db, citing, cited, "We respectfully follow Ramesh v. State.", "Ramesh v. State")
    await db.commit()

    first = await service.extract_for_judgment(db, citing.id)
    second = await service.extract_for_judgment(db, citing.id)

    assert first["treatments_created"] == 1
    assert second["treatments_created"] == 0
    assert second["treatments_updated"] == 1
    assert len(await service.treatment_history(db, cited.id)) == 1


async def test_review_queue_puts_the_dangerous_ones_first(db) -> None:
    await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State")
    mild = await make_judgment(db, source, "Mild v Ramesh")
    await cite(db, mild, cited, "Ramesh v. State is distinguishable on the facts.", "Ramesh v. State")
    severe = await make_judgment(db, source, "Severe v Ramesh")
    await cite(db, severe, cited, "Ramesh v. State is hereby overruled.", "Ramesh v. State")
    await db.commit()

    await service.extract_for_judgment(db, mild.id)
    await service.extract_for_judgment(db, severe.id)

    queue = await service.pending_review(db)
    assert [row["treatment"] for row in queue][:2] == ["overruled", "distinguished"]


async def test_draft_citing_an_overruled_authority_is_flagged_not_blocked(db) -> None:
    """The Trust Score reports damaged authority and says who has confirmed it.

    It must never block: the approval gate belongs to the lawyer, and an
    unverified machine reading is not grounds for stopping their filing.
    """
    from app.models.drafting import LegalDraft, LegalDraftSection, LegalDraftStatus
    from app.models.matter import Matter
    from app.services.drafting import verify as draft_verify

    actor = await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Ramesh v State")
    cited.neutral_citation = "(2015) 4 SCC 1"
    citing = await make_judgment(db, source, "Larger Bench v Ramesh")
    await cite(db, citing, cited, "Ramesh v. State is hereby overruled.", "Ramesh v. State")
    await db.commit()
    await service.extract_for_judgment(db, citing.id)

    matter = Matter(
        title="Cheque dishonour", jurisdiction="India", organization_id=actor.organization_id
    )
    db.add(matter)
    await db.flush()
    draft = LegalDraft(
        matter_id=matter.id,
        title="Written submissions",
        draft_type="application",
        status=LegalDraftStatus.DRAFT,
        language="en",
    )
    db.add(draft)
    await db.flush()
    db.add(
        LegalDraftSection(
            draft_id=draft.id,
            section_key="grounds",
            title_en="Grounds",
            body_en="The petitioner relies on (2015) 4 SCC 1 in support of this ground.",
            position=1,
        )
    )
    await db.commit()

    report = await draft_verify.verify_draft(db, draft)
    flagged = [f for f in report["findings"] if f["rule_code"] == "authority.overruled"]
    assert flagged, f"expected an overruled-authority finding, got {report['findings']}"
    assert flagged[0]["level"] == "high"
    assert "Ramesh v State" in flagged[0]["title"]
    assert "no lawyer has confirmed" in flagged[0]["explanation"]

    # Flagged, never blocking: the report is advisory and the draft is untouched.
    assert 0 <= report["trust_score"] <= 100
    assert draft.status is LegalDraftStatus.DRAFT


async def test_healthy_authority_raises_no_finding(db) -> None:
    from app.models.drafting import LegalDraft, LegalDraftSection, LegalDraftStatus
    from app.models.matter import Matter
    from app.services.drafting import verify as draft_verify

    actor = await make_actor(db)
    source = await make_source(db)
    cited = await make_judgment(db, source, "Good Law v State")
    cited.neutral_citation = "(2016) 2 SCC 9"
    follower = await make_judgment(db, source, "Follower v Good Law")
    await cite(db, follower, cited, "We respectfully follow Good Law v. State.", "Good Law v. State")
    await db.commit()
    await service.extract_for_judgment(db, follower.id)

    matter = Matter(
        title="Recovery suit", jurisdiction="India", organization_id=actor.organization_id
    )
    db.add(matter)
    await db.flush()
    draft = LegalDraft(
        matter_id=matter.id,
        title="Plaint",
        draft_type="petition",
        status=LegalDraftStatus.DRAFT,
        language="en",
    )
    db.add(draft)
    await db.flush()
    db.add(
        LegalDraftSection(
            draft_id=draft.id,
            section_key="grounds",
            title_en="Grounds",
            body_en="The plaintiff relies on (2016) 2 SCC 9.",
            position=1,
        )
    )
    await db.commit()

    report = await draft_verify.verify_draft(db, draft)
    authority_findings = [
        f for f in report["findings"] if f["rule_code"].startswith("authority.")
    ]
    assert not authority_findings
