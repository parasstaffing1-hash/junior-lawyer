"""Judge intelligence is an aggregation over recorded rows — never prediction.

A profile must count only matters and hearings the firm actually recorded, and
every count must trace to source rows the caller can open.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.evidence import EvidenceItem, LitigationIssue
from app.models.matter import Matter, MatterStatus
from app.models.procedure import Hearing, HearingStatus
from app.models.security import (
    ConfidentialityLevel,
    MatterAccessMode,
    MatterSecurityProfile,
    Organization,
    OrganizationMembership,
    OrganizationRole,
    SecurityUser,
)
from app.services.intelligence import judges
from app.services.security.context import ActorContext
from app.services.security.crypto import hash_password
from app.services.security.permissions import decide_matter_access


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


async def test_profile_aggregates_recorded_history(db) -> None:
    actor = await make_actor(db)
    matter = Matter(
        title="Sharma v. Singh — suit for recovery",
        court_name="District Court, Delhi",
        jurisdiction="India",
        organization_id=actor.organization_id,
        status=MatterStatus.ACTIVE,
    )
    db.add(matter)
    await db.flush()

    issue = LitigationIssue(matter_id=matter.id, code="limitation", title="Limitation for recovery suit")
    db.add(issue)
    await db.flush()

    now = datetime.now(timezone.utc)
    db.add_all(
        [
            Hearing(
                matter_id=matter.id,
                court_name="District Court, Delhi",
                judge_or_bench="Justice Sharma",
                scheduled_for=date(2026, 1, 10),
                status=HearingStatus.ADJOURNED,
                created_at=now,
                updated_at=now,
            ),
            Hearing(
                matter_id=matter.id,
                court_name="District Court, Delhi",
                judge_or_bench="Justice Sharma",
                scheduled_for=date(2026, 2, 14),
                status=HearingStatus.COMPLETED,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    await db.commit()

    profile = await judges.build_profile(
        db, actor, name="Justice Sharma", court_name="District Court, Delhi"
    )

    assert profile.verified is True
    assert profile.matters_appeared == 1
    assert profile.adjournment_count == 1
    assert profile.disposals == 1
    assert profile.stats_json["hearing_gap_days_avg"] == 35
    assert profile.stats_json["verified_source_count"] >= 1
    assert profile.sources_json, "profile must carry source rows back to the user"


async def test_unknown_judge_profile_stays_building(db) -> None:
    actor = await make_actor(db)
    profile = await judges.build_profile(
        db, actor, name="Justice Never Seen", court_name="High Court of Bombay"
    )
    assert profile.verified is False
    assert profile.matters_appeared == 0
    # The profile still links to zero sources — nothing invented.
    assert profile.sources_json == []


async def test_profiles_from_invisible_matters_are_not_returned(db) -> None:
    """A profile whose sources are all matters the caller cannot see must be
    hidden from list and fetch — its counts are aggregates over those matters."""
    actor = await make_actor(db)
    now = datetime.now(timezone.utc)

    # A normal matter the actor can open (District Court, Delhi).
    visible_matter = Matter(
        title="Gupta v. Jain — specific performance",
        court_name="District Court, Delhi",
        jurisdiction="India",
        organization_id=actor.organization_id,
        status=MatterStatus.ACTIVE,
    )
    db.add(visible_matter)
    await db.flush()
    db.add(
        Hearing(
            matter_id=visible_matter.id,
            court_name="District Court, Delhi",
            judge_or_bench="Justice Kapoor",
            scheduled_for=date(2026, 3, 2),
            status=HearingStatus.ADJOURNED,
            created_at=now,
            updated_at=now,
        )
    )

    # A matter behind an explicit wall the actor has no grant for (a different
    # court, so its judge's profile draws no visible hearings by accident).
    walled_matter = Matter(
        title="Mehta v. Mehta — confidential matter",
        court_name="High Court of Delhi",
        jurisdiction="India",
        organization_id=actor.organization_id,
        status=MatterStatus.ACTIVE,
    )
    db.add(walled_matter)
    await db.flush()
    db.add(
        MatterSecurityProfile(
            matter_id=walled_matter.id,
            classification=ConfidentialityLevel.CONFIDENTIAL,
            access_mode=MatterAccessMode.EXPLICIT,
        )
    )
    db.add(
        Hearing(
            matter_id=walled_matter.id,
            court_name="High Court of Delhi",
            judge_or_bench="Justice Verma",
            scheduled_for=date(2026, 4, 11),
            status=HearingStatus.COMPLETED,
            created_at=now,
            updated_at=now,
        )
    )
    await db.commit()

    # Sanity: the actor genuinely cannot open the walled matter.
    assert (await decide_matter_access(db, actor, walled_matter.id)).allowed is False

    kapoor = await judges.build_profile(db, actor, name="Justice Kapoor", court_name="District Court, Delhi")
    verma = await judges.build_profile(db, actor, name="Justice Verma", court_name="High Court of Delhi")
    # The walled matter's hearing still lands in Verma's sources (the leak
    # path) — the listing must hide the profile because of it.
    assert any(str(walled_matter.id) == s["matter_id"] for s in verma.sources_json)

    listed = await judges.list_profiles(db, actor)
    listed_ids = {str(p.id) for p in listed}
    assert str(kapoor.id) in listed_ids
    assert str(verma.id) not in listed_ids

    await judges.get_profile(db, actor, kapoor.id)  # no raise
    try:
        await judges.get_profile(db, actor, verma.id)
        raise AssertionError("walled profile must be a 404, not returned")
    except Exception as exc:  # HTTPException(404)
        assert getattr(exc, "status_code", None) == 404


async def test_citation_aggregate_records_matter_ids_not_issue_ids(db) -> None:
    """The frequently-cited-authorities view must point at matters.

    `matters_json` previously stored the *issue* id under the `matter_id` key,
    so a lawyer following the link to verify a count landed on a row that is
    not a matter at all. Two issues on one matter must also collapse to a
    single matter entry rather than double-counting it.
    """
    from app.models.evidence import IssueAuthorityLink

    actor = await make_actor(db)
    matter = Matter(
        title="Verma v. State — bail",
        court_name="High Court of Delhi",
        jurisdiction="India",
        organization_id=actor.organization_id,
        status=MatterStatus.ACTIVE,
    )
    db.add(matter)
    await db.flush()

    first = LitigationIssue(matter_id=matter.id, code="bail", title="Entitlement to bail")
    second = LitigationIssue(matter_id=matter.id, code="delay", title="Delay in trial")
    db.add_all([first, second])
    await db.flush()

    # The same authority cited on both issues of the same matter.
    db.add_all(
        [
            IssueAuthorityLink(
                issue_id=first.id,
                citation="(2020) 5 SCC 1",
                proposition="Bail is the rule",
                verified=True,
            ),
            IssueAuthorityLink(
                issue_id=second.id,
                citation="(2020) 5 SCC 1",
                proposition="Delay favours the accused",
                verified=True,
            ),
        ]
    )
    now = datetime.now(timezone.utc)
    db.add(
        Hearing(
            matter_id=matter.id,
            court_name="High Court of Delhi",
            judge_or_bench="Justice Verma",
            scheduled_for=date(2026, 3, 3),
            status=HearingStatus.COMPLETED,
            created_at=now,
            updated_at=now,
        )
    )
    await db.commit()

    profile = await judges.build_profile(
        db, actor, name="Justice Verma", court_name="High Court of Delhi"
    )
    aggregates = await judges.profile_citations(db, actor, profile.id)
    assert aggregates, "the cited authority should produce an aggregate"

    entry = next(a for a in aggregates if a.citation_key == "(2020) 5 SCC 1")
    recorded = [row["matter_id"] for row in entry.matters_json]
    assert recorded == [str(matter.id)], (
        "matters_json must carry the matter id once, not one entry per issue"
    )
    issue_ids = {str(first.id), str(second.id)}
    assert not issue_ids.intersection(recorded), "issue ids must never appear as matter ids"
