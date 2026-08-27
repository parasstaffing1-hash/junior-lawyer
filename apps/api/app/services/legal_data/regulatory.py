"""Regulatory change alerts service.

Watches are org-scoped rows over a statute section (or a matter, when the
watch is tied to one). Checking a watch materialises changes from the existing
legal-data tables — `StatuteAmendmentEvent` for statute watches — with a
dedupe key per upstream event, so a re-check never double-alerts. Judgment and
notification watches are filled by recorded changes, because no open feed
exists for them.

The alerts describe what changed and where; they are rows a lawyer reviews.
Nothing here claims to be the law, and nothing here writes to a matter.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.legal_data_ops import StatuteAmendmentEvent
from app.models.regulatory import (
    RegulatoryChange,
    RegulatoryChangeKind,
    RegulatoryChangeSeverity,
    RegulatoryChangeStatus,
    RegulatoryWatch,
    RegulatoryWatchStatus,
)
from app.models.security import MatterAccessLevel
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access


async def _ensure_scope(
    db: AsyncSession, actor: ActorContext, matter_id: UUID | None
) -> None:
    if matter_id is not None:
        decision = await decide_matter_access(
            db, actor, matter_id, required=MatterAccessLevel.WORK
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail=decision.reason)


async def create_watch(
    db: AsyncSession,
    actor: ActorContext,
    *,
    matter_id: UUID | None,
    source_kind: str,
    source_id: UUID | None,
    label: str,
) -> RegulatoryWatch:
    await _ensure_scope(db, actor, matter_id)
    row = RegulatoryWatch(
        organization_id=actor.organization_id,
        matter_id=matter_id,
        source_kind=source_kind,
        source_id=source_id,
        label=label,
        status=RegulatoryWatchStatus.ACTIVE,
        config_json={"source_kind": source_kind},
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A watch on this source already exists for the organization",
        ) from None
    await db.refresh(row)
    return row


async def list_watches(
    db: AsyncSession,
    actor: ActorContext,
    *,
    matter_id: UUID | None = None,
) -> list[RegulatoryWatch]:
    stmt = (
        select(RegulatoryWatch)
        .where(RegulatoryWatch.organization_id == actor.organization_id)
        .order_by(RegulatoryWatch.created_at.desc())
    )
    if matter_id is not None:
        await _ensure_scope(db, actor, matter_id)
        stmt = stmt.where(
            (RegulatoryWatch.matter_id == matter_id) | (RegulatoryWatch.matter_id.is_(None))
        )
    return list((await db.scalars(stmt)).all())


async def update_watch_status(
    db: AsyncSession,
    actor: ActorContext,
    watch_id: UUID,
    *,
    status: RegulatoryWatchStatus,
) -> RegulatoryWatch:
    row = await _get_watch(db, actor, watch_id)
    row.status = status
    await db.commit()
    await db.refresh(row)
    return row


async def _get_watch(db: AsyncSession, actor: ActorContext, watch_id: UUID) -> RegulatoryWatch:
    row = await db.get(RegulatoryWatch, watch_id)
    if row is None or row.organization_id != actor.organization_id:
        raise HTTPException(status_code=404, detail="Regulatory watch not found")
    return row


async def _materialise(
    db: AsyncSession,
    actor: ActorContext,
    watch: RegulatoryWatch,
    *,
    change_kind: RegulatoryChangeKind,
    summary: str,
    detail_text: str | None,
    dedupe_key: str,
    severity: RegulatoryChangeSeverity,
    detected_at: datetime,
    source_kind: str | None = None,
    source_id: UUID | None = None,
    source_label: str | None = None,
) -> RegulatoryChange | None:
    existing = await db.scalar(
        select(RegulatoryChange.id).where(
            RegulatoryChange.watch_id == watch.id,
            RegulatoryChange.dedupe_key == dedupe_key,
        )
    )
    if existing is not None:
        return None
    row = RegulatoryChange(
        organization_id=watch.organization_id,
        watch_id=watch.id,
        matter_id=watch.matter_id,
        change_kind=change_kind,
        severity=severity,
        status=RegulatoryChangeStatus.NEW,
        summary=summary,
        detail_text=detail_text,
        source_kind=source_kind or watch.source_kind,
        source_id=source_id or watch.source_id,
        source_label=source_label or watch.label,
        dedupe_key=dedupe_key,
        detected_at=detected_at,
    )
    db.add(row)
    return row


async def check_watches(
    db: AsyncSession,
    actor: ActorContext,
    *,
    matter_id: UUID | None = None,
    watch_ids: list[UUID] | None = None,
) -> dict:
    """Scans the legal-data diff sources and materialises new changes.

    Today the only open diff source is `StatuteAmendmentEvent` against watched
    statute sections. Judgment and notification watches yield nothing here by
    design — they are filled by `record_change`, because no open feed exists
    for them (the roadmap's data-access decision, not a code gap).
    """
    stmt = (
        select(RegulatoryWatch)
        .where(
            RegulatoryWatch.organization_id == actor.organization_id,
            RegulatoryWatch.status == RegulatoryWatchStatus.ACTIVE,
        )
        .order_by(RegulatoryWatch.created_at)
    )
    if watch_ids:
        stmt = stmt.where(RegulatoryWatch.id.in_(watch_ids))
    watches = list((await db.scalars(stmt)).all())

    checked = 0
    new_changes = 0
    now = datetime.now(UTC)
    for watch in watches:
        if watch.source_kind != "statute" or watch.source_id is None:
            continue
        events = list(
            (
                await db.scalars(
                    select(StatuteAmendmentEvent).where(
                        StatuteAmendmentEvent.section_id == watch.source_id
                    )
                )
            ).all()
        )
        checked += 1
        for event in events:
            kind = {
                "section_removed_from_manifest": RegulatoryChangeKind.REPEAL,
                "section_added": RegulatoryChangeKind.AMENDMENT,
                "section_changed": RegulatoryChangeKind.AMENDMENT,
                "statute_metadata_changed": RegulatoryChangeKind.AMENDMENT,
            }.get((event.event_kind or "").casefold(), RegulatoryChangeKind.AMENDMENT)
            section_ref = f"s. {event.section_number}" if event.section_number else "the section"
            changed_fields = sorted(
                set((event.after_json or {}).keys()) - set((event.before_json or {}).keys())
            ) or list((event.after_json or {}).keys())[:8]
            row = await _materialise(
                db,
                actor,
                watch,
                change_kind=kind,
                summary=(
                    f"{watch.label}: {section_ref} changed "
                    f"({(event.event_kind or 'section_changed').replace('_', ' ')})"
                ),
                detail_text=(
                    f"Changed fields: {', '.join(changed_fields)}" if changed_fields else None
                ),
                dedupe_key=f"amendment:{event.id}",
                severity=RegulatoryChangeSeverity.MEDIUM,
                detected_at=event.detected_at or now,
                source_label=watch.label,
            )
            if row is not None:
                new_changes += 1
        watch.last_checked_at = now
    await db.commit()
    return {"checked": checked, "new_changes": new_changes}


async def record_change(
    db: AsyncSession,
    actor: ActorContext,
    watch_id: UUID,
    *,
    change_kind: RegulatoryChangeKind,
    summary: str,
    detail_text: str | None,
    severity: RegulatoryChangeSeverity,
    detected_on: date | None = None,
) -> RegulatoryChange:
    """Records a change a lawyer observed (a notification, a new judgment,
    an amendment read in the Gazette). Deduped by the summary, so re-recording
    the same observation does not double-alert."""
    watch = await _get_watch(db, actor, watch_id)
    detected_at = (
        datetime.combine(detected_on, datetime.min.time(), tzinfo=UTC)
        if detected_on
        else datetime.now(UTC)
    )
    row = await _materialise(
        db,
        actor,
        watch,
        change_kind=change_kind,
        summary=summary,
        detail_text=detail_text,
        dedupe_key=f"manual:{summary.casefold()}",
        severity=severity,
        detected_at=detected_at,
    )
    await db.commit()
    if row is None:
        raise HTTPException(status_code=409, detail="This change is already recorded")
    await db.refresh(row)
    return row


async def list_changes(
    db: AsyncSession,
    actor: ActorContext,
    *,
    matter_id: UUID | None = None,
    watch_id: UUID | None = None,
) -> list[RegulatoryChange]:
    stmt = (
        select(RegulatoryChange)
        .where(RegulatoryChange.organization_id == actor.organization_id)
        .order_by(RegulatoryChange.detected_at.desc())
    )
    if matter_id is not None:
        await _ensure_scope(db, actor, matter_id)
        stmt = stmt.where(
            (RegulatoryChange.matter_id == matter_id) | (RegulatoryChange.matter_id.is_(None))
        )
    if watch_id is not None:
        await _get_watch(db, actor, watch_id)
        stmt = stmt.where(RegulatoryChange.watch_id == watch_id)
    return list((await db.scalars(stmt)).all())


async def update_change_status(
    db: AsyncSession,
    actor: ActorContext,
    change_id: UUID,
    *,
    status: RegulatoryChangeStatus,
) -> RegulatoryChange:
    row = await db.get(RegulatoryChange, change_id)
    if row is None or row.organization_id != actor.organization_id:
        raise HTTPException(status_code=404, detail="Regulatory change not found")
    row.status = status
    await db.commit()
    await db.refresh(row)
    return row
