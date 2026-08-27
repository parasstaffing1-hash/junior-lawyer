"""Regulatory change alerts: watches, the statute diff check, recorded changes.

The dedupe guarantee is the point: the same upstream amendment is alerted once
per watch, and re-checking never duplicates. Judgment and notification watches
are filled by recorded changes because no open feed exists for them.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

pytest.importorskip("aiosqlite")
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.legal_corpus import LegalSource, LegalSourceKind, Statute, StatuteSection
from app.models.legal_data_ops import StatuteAmendmentEvent
from app.models.matter import Matter
from app.models.regulatory import (
    RegulatoryChangeKind,
    RegulatoryChangeSeverity,
    RegulatoryChangeStatus,
    RegulatoryWatchStatus,
)
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.legal_data import regulatory as service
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
    organization = Organization(name="Alert Chambers", slug="alert-chambers")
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


async def make_section(db: AsyncSession, actor: ActorContext) -> StatuteSection:
    source = LegalSource(
        code="india-code",
        name="India Code",
        kind=LegalSourceKind.INDIA_CODE,
        jurisdiction="India",
    )
    db.add(source)
    await db.flush()
    statute = Statute(
        source_id=source.id,
        external_id="ni-act",
        title_en="Negotiable Instruments Act, 1881",
        act_year=1881,
    )
    db.add(statute)
    await db.flush()
    section = StatuteSection(
        statute_id=statute.id,
        section_key="138",
        section_number="138",
        heading_en="Dishonour of cheque",
        text_en="Where any cheque drawn by a person is returned unpaid...",
    )
    db.add(section)
    await db.commit()
    await db.refresh(section)
    return section


async def test_watch_create_and_duplicate_conflict(db) -> None:
    actor = await make_actor(db)
    section = await make_section(db, actor)

    watch = await service.create_watch(
        db, actor, matter_id=None, source_kind="statute", source_id=section.id,
        label="s.138 NI Act — cheque bounce matters",
    )
    assert watch.status == RegulatoryWatchStatus.ACTIVE

    with pytest.raises(HTTPException) as exc:
        await service.create_watch(
            db, actor, matter_id=None, source_kind="statute", source_id=section.id,
            label="Duplicate watch",
        )
    assert exc.value.status_code == 409


async def test_check_materialises_amendment_once(db) -> None:
    actor = await make_actor(db)
    section = await make_section(db, actor)
    watch = await service.create_watch(
        db, actor, matter_id=None, source_kind="statute", source_id=section.id,
        label="s.138 NI Act",
    )

    event = StatuteAmendmentEvent(
        organization_id=actor.organization_id,
        statute_id=section.statute_id,
        section_id=section.id,
        event_kind="section_changed",
        section_number="138",
        detected_at=datetime.now(UTC),
        before_json={"text_en": "old"},
        after_json={"text_en": "new text"},
    )
    db.add(event)
    await db.commit()

    first = await service.check_watches(db, actor)
    assert first["checked"] == 1
    assert first["new_changes"] == 1

    changes = await service.list_changes(db, actor)
    assert len(changes) == 1
    assert changes[0].change_kind == RegulatoryChangeKind.AMENDMENT
    assert changes[0].status == RegulatoryChangeStatus.NEW
    assert "138" in changes[0].summary

    # Re-checking must not duplicate.
    second = await service.check_watches(db, actor)
    assert second["checked"] == 1
    assert second["new_changes"] == 0
    assert len(await service.list_changes(db, actor)) == 1

    await db.refresh(watch)
    assert watch.last_checked_at is not None


async def test_record_change_dedupes_and_status_flow(db) -> None:
    actor = await make_actor(db)
    section = await make_section(db, actor)
    watch = await service.create_watch(
        db, actor, matter_id=None, source_kind="judgment", source_id=section.id,
        label="Leading judgment on s.138",
    )

    change = await service.record_change(
        db, actor, watch.id,
        change_kind=RegulatoryChangeKind.NEW_JUDGMENT,
        summary="Supreme Court clarifies presumption under s.139",
        detail_text="Observed in the Gazette/legal news",
        severity=RegulatoryChangeSeverity.HIGH,
    )
    assert change.matter_id is None
    assert change.severity == RegulatoryChangeSeverity.HIGH

    with pytest.raises(HTTPException) as exc:
        await service.record_change(
            db, actor, watch.id,
            change_kind=RegulatoryChangeKind.NEW_JUDGMENT,
            summary="Supreme Court clarifies presumption under s.139",
            detail_text="duplicate",
            severity=RegulatoryChangeSeverity.HIGH,
        )
    assert exc.value.status_code == 409

    updated = await service.update_change_status(
        db, actor, change.id, status=RegulatoryChangeStatus.SEEN
    )
    assert updated.status == RegulatoryChangeStatus.SEEN


async def test_scheduler_queues_daily_regulatory_check(db) -> None:
    """The scheduler tick enqueues the regulatory check once per day bucket,
    so a re-tick the same day cannot double-queue it."""
    from app.models.jobs import BackgroundJob, JobKind, JobStatus
    from app.services.system_health import scheduler

    actor = await make_actor(db)
    # The scheduler only runs under an owner/admin/partner membership.
    membership = await db.scalar(
        select(OrganizationMembership).where(OrganizationMembership.organization_id == actor.organization_id)
    )
    membership.role = OrganizationRole.OWNER
    await db.commit()

    result = await scheduler.tick(db, actor.organization_id)
    kinds = [item["kind"] for item in result["queued"]]
    assert JobKind.REGULATORY_CHECK.value in kinds

    jobs = (
        await db.scalars(
            select(BackgroundJob).where(BackgroundJob.kind == JobKind.REGULATORY_CHECK)
        )
    ).all()
    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.QUEUED
    assert "scheduled-regulatory:" in jobs[0].idempotency_key

    # A second tick the same day is a no-op for the regulatory check.
    second = await scheduler.tick(db, actor.organization_id)
    jobs = (
        await db.scalars(
            select(BackgroundJob).where(BackgroundJob.kind == JobKind.REGULATORY_CHECK)
        )
    ).all()
    assert len(jobs) == 1


async def test_matter_scoped_watch(db) -> None:
    actor = await make_actor(db)
    section = await make_section(db, actor)
    matter = Matter(title="Cheque bounce matter", jurisdiction="India", organization_id=actor.organization_id)
    db.add(matter)
    await db.commit()
    await db.refresh(matter)

    watch = await service.create_watch(
        db, actor, matter_id=matter.id, source_kind="statute", source_id=section.id,
        label="s.138 for this matter",
    )
    assert watch.matter_id == matter.id

    changes = await service.record_change(
        db, actor, watch.id,
        change_kind=RegulatoryChangeKind.NOTIFICATION,
        summary="Gazette notification affecting this matter",
        detail_text=None,
        severity=RegulatoryChangeSeverity.MEDIUM,
    )
    assert changes.matter_id == matter.id

    scoped = await service.list_changes(db, actor, matter_id=matter.id)
    assert len(scoped) == 1
    unscoped = await service.list_changes(db, actor)
    assert len(unscoped) == 1
