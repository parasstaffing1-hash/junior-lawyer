"""Judge intelligence: verifiable history, not prediction.

A profile is an aggregation over the firm's own records — the matters that
have appeared before a bench, what subjects they turned on, which authorities
were cited, how hearings spaced out. No outcome prediction appears anywhere:
a disposal is a recorded hearing result, and the profile links back to the
matters it was built from so a lawyer can verify every number.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import IssueAuthorityLink, LitigationIssue
from app.models.intelligence import MatterFact
from app.models.judges import JudgeCitationAggregate, JudgeProfile, JudgeProfileStatus
from app.models.matter import Matter, MatterStatus
from app.models.procedure import Hearing, HearingStatus
from app.services.security.context import ActorContext
from app.services.security.permissions import visible_matter_ids


def _normalize_judge(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u0900-\u097F]+", " ", name.casefold())).strip()


def _subject_of(matter: Matter, facts: list[MatterFact], issues: list[LitigationIssue]) -> str:
    """A one-line subject label from the matter's recorded issues."""
    if issues:
        return issues[0].title
    for fact in facts:
        if fact.label:
            return fact.label
    return matter.title or "Unspecified"


async def _matter_rows(db: AsyncSession, actor: ActorContext, judge_name: str, court_name: str) -> list[Matter]:
    visible = await visible_matter_ids(db, actor)
    if not visible:
        return []
    rows = list(
        (
            await db.scalars(
                select(Matter).where(
                    Matter.id.in_(visible),
                    Matter.court_name == court_name,
                    func.lower(Matter.title).contains(judge_name.split()[0].casefold()),
                )
            )
        ).all()
    )
    # The fallback is hearings: a bench is recorded on the hearing row even
    # when the matter title does not carry it.
    hearing_matter_ids = list(
        (
            await db.scalars(
                select(Hearing.matter_id).where(
                    Hearing.matter_id.in_(visible),
                    Hearing.court_name == court_name,
                    func.lower(Hearing.judge_or_bench).contains(judge_name.split()[0].casefold()),
                )
            )
        ).all()
    )
    if hearing_matter_ids:
        rows = list((await db.scalars(select(Matter).where(Matter.id.in_(hearing_matter_ids)))).all())
    return rows


async def build_profile(
    db: AsyncSession,
    actor: ActorContext,
    *,
    name: str,
    court_name: str,
) -> JudgeProfile:
    """Upserts a profile for a judge as seen in the firm's records and returns
    it with fresh aggregations. Source-linked; every count traces to rows."""
    normalized = _normalize_judge(name)
    if not normalized:
        raise HTTPException(422, "Judge name is required")

    profile = await db.scalar(
        select(JudgeProfile).where(
            JudgeProfile.organization_id == actor.organization_id,
            JudgeProfile.normalized_name == normalized,
            JudgeProfile.court_name == court_name,
        )
    )
    if not profile:
        profile = JudgeProfile(
            organization_id=actor.organization_id,
            name=name,
            normalized_name=normalized,
            court_name=court_name,
            status=JudgeProfileStatus.BUILDING,
        )
        db.add(profile)
        await db.flush()

    matters = await _matter_rows(db, actor, name, court_name)
    hearings = list(
        (
            await db.scalars(
                select(Hearing).where(
                    Hearing.court_name == court_name,
                    func.lower(Hearing.judge_or_bench).contains(normalized.split()[0]),
                )
            )
        ).all()
    )
    matter_ids = [m.id for m in matters] + [h.matter_id for h in hearings if h.matter_id]
    matter_ids = list(dict.fromkeys(str(m) for m in matter_ids))

    profile.matters_appeared = len(matters)
    profile.matters_ongoing = sum(1 for m in matters if m.status == MatterStatus.ACTIVE)
    profile.matters_closed = sum(1 for m in matters if m.status in {MatterStatus.CLOSED, MatterStatus.ARCHIVED})
    profile.adjournment_count = sum(
        1 for h in hearings if h.status == HearingStatus.ADJOURNED
    )
    profile.disposals = sum(1 for h in hearings if h.status == HearingStatus.COMPLETED)
    profile.sources_json = [{"matter_id": mid} for mid in matter_ids]

    # Subjects: what matters before this bench turned on.
    subjects: Counter[str] = Counter()
    for matter in matters:
        facts = list(
            (await db.scalars(select(MatterFact).where(MatterFact.matter_id == matter.id).limit(5))).all()
        )
        issues = list(
            (await db.scalars(select(LitigationIssue).where(LitigationIssue.matter_id == matter.id).limit(5))).all()
        )
        subjects[_subject_of(matter, facts, issues)] += 1

    # Hearing gaps: typical intervals between consecutive hearings.
    by_matter: dict[UUID, list] = defaultdict(list)
    for hearing in hearings:
        by_matter[hearing.matter_id].append(hearing.scheduled_for)
    gaps: list[int] = []
    for dates in by_matter.values():
        ordered = sorted(dates)
        for earlier, later in zip(ordered, ordered[1:]):
            days = (later.date() - earlier.date()).days
            if 0 < days <= 400:
                gaps.append(days)
    average_gap = round(sum(gaps) / len(gaps), 1) if gaps else None

    profile.stats_json = {
        "subjects": dict(subjects.most_common(12)),
        "hearing_gap_days_avg": average_gap,
        "hearing_gap_sample": len(gaps),
        "disposal_rate": round(profile.disposals / max(1, profile.matters_closed + profile.disposals), 3),
        "verified_source_count": len(matter_ids),
    }
    profile.last_refreshed_at = datetime.now(timezone.utc)
    if profile.matters_appeared > 0:
        profile.status = JudgeProfileStatus.VERIFIED
        profile.verified = True

    # Citation aggregates: authorities tied to issues on those matters.
    # The issue -> matter map is kept because the aggregate records the
    # *matters* an authority was cited in, and a link row only knows its issue.
    issue_to_matter: dict[UUID, UUID] = {}
    for matter in matters:
        for issue in (
            await db.scalars(select(LitigationIssue).where(LitigationIssue.matter_id == matter.id).limit(20))
        ).all():
            issue_to_matter[issue.id] = matter.id
    issue_ids = list(issue_to_matter)
    links = (
        list(
            (
                await db.scalars(
                    select(IssueAuthorityLink).where(
                        IssueAuthorityLink.issue_id.in_(issue_ids) if issue_ids else IssueAuthorityLink.id.in_([])
                    )
                )
            ).all()
        )
        if issue_ids
        else []
    )
    citation_counts: Counter[str] = Counter()
    for link in links:
        key = link.citation or link.authority_type.value
        citation_counts[key] += 1

    def _cited_in(key: str) -> list[dict]:
        """The distinct matters this authority was cited in.

        Deduped: one authority cited on three issues of the same matter is one
        matter, not three. This previously recorded the *issue* id under the
        `matter_id` key, so the "matters this authority was cited in" view
        pointed at rows that are not matters at all.
        """
        matter_keys: list[str] = []
        for link in links:
            if (link.citation or link.authority_type.value) != key:
                continue
            matter_id = issue_to_matter.get(link.issue_id)
            if matter_id is None:
                continue
            if str(matter_id) not in matter_keys:
                matter_keys.append(str(matter_id))
        return [{"matter_id": mid} for mid in matter_keys[:20]]
    for key, count in citation_counts.most_common(25):
        existing = await db.scalar(
            select(JudgeCitationAggregate).where(
                JudgeCitationAggregate.judge_profile_id == profile.id,
                JudgeCitationAggregate.citation_key == key,
            )
        )
        label = next((link.citation for link in links if (link.citation or link.authority_type.value) == key), key)
        if existing:
            existing.times_cited = count
            existing.citation_label = label
            existing.matters_json = _cited_in(key)
        else:
            db.add(
                JudgeCitationAggregate(
                    judge_profile_id=profile.id,
                    citation_key=key,
                    citation_label=label,
                    authority_type="other",
                    times_cited=count,
                    matters_json=_cited_in(key),
                )
            )
    await db.commit()
    await db.refresh(profile)
    return profile


def _profile_matter_ids(profile: JudgeProfile) -> set[UUID]:
    """Matter ids this profile was built from. A profile whose sources are all
    in matters the caller cannot see must not be returned at all — the counts
    are aggregates over those matters."""
    ids: set[UUID] = set()
    for source in profile.sources_json or []:
        raw = source.get("matter_id") if isinstance(source, dict) else None
        if not raw:
            continue
        try:
            ids.add(UUID(str(raw)))
        except ValueError:
            continue
    return ids


def _profile_visible(profile: JudgeProfile, visible: set[UUID]) -> bool:
    matter_ids = _profile_matter_ids(profile)
    # A profile with no matter sources (manually created, or nothing matched)
    # has nothing to leak and stays listable.
    return not matter_ids or bool(matter_ids & visible)


async def list_profiles(db: AsyncSession, actor: ActorContext, *, limit: int = 100) -> list[JudgeProfile]:
    visible = await visible_matter_ids(db, actor)
    rows = list(
        (
            await db.scalars(
                select(JudgeProfile)
                .where(JudgeProfile.organization_id == actor.organization_id)
                .order_by(JudgeProfile.matters_appeared.desc(), JudgeProfile.updated_at.desc())
                .limit(limit * 5)
            )
        ).all()
    )
    return [row for row in rows if _profile_visible(row, visible)][:limit]


async def get_profile(db: AsyncSession, actor: ActorContext, profile_id: UUID) -> JudgeProfile:
    row = await db.get(JudgeProfile, profile_id)
    if not row or row.organization_id != actor.organization_id:
        raise HTTPException(404, "Judge profile not found")
    visible = await visible_matter_ids(db, actor)
    if not _profile_visible(row, visible):
        raise HTTPException(404, "Judge profile not found")
    return row


async def profile_citations(db: AsyncSession, actor: ActorContext, profile_id: UUID) -> list[JudgeCitationAggregate]:
    row = await get_profile(db, actor, profile_id)
    return list(
        (
            await db.scalars(
                select(JudgeCitationAggregate)
                .where(JudgeCitationAggregate.judge_profile_id == row.id)
                .order_by(JudgeCitationAggregate.times_cited.desc())
            )
        ).all()
    )
