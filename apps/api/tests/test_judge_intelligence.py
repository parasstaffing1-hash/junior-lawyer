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
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.intelligence import judges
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
