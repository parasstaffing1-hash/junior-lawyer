"""Firm knowledge: similar matters from the firm's own closed work.

The knowledge service holds curated assets; this is the complementary raw
memory — what actually happened on other matters. `find_similar_matters`
builds a searchable profile from each matter's title, facts, issues,
authorities, drafts and recorded outcomes, then ranks them against a query
matter with the same lexical ranking the knowledge search uses.

Scope: the requesting organization only. Another firm's matters never enter
the candidate set, and per-matter access still applies — a similar matter the
caller cannot view is returned as a redacted entry, not leaked.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.drafting import LegalDraft
from app.models.evidence import IssueAuthorityLink, LitigationIssue
from app.models.intelligence import FactStatus, MatterFact
from app.models.knowledge import KnowledgeAsset
from app.models.matter import Matter, MatterStatus
from app.models.security import MatterAccessLevel
from app.services.knowledge.ranking import rank_knowledge
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access, visible_matter_ids


def _profile(matter: Matter, facts: list[MatterFact], issues: list[LitigationIssue],
             authorities: list[IssueAuthorityLink], drafts: list[LegalDraft],
             assets: list[KnowledgeAsset]) -> str:
    parts = [
        matter.title,
        matter.description or "",
        matter.case_number or "",
        " ".join(f"{f.label} {f.value_text}" for f in facts),
        " ".join(f"{i.title} {i.code}" for i in issues),
        " ".join(f"{a.citation or ''} {a.proposition}" for a in authorities),
        " ".join(f"{d.title} {d.draft_type.value}" for d in drafts),
        " ".join(a.title for a in assets),
    ]
    return " ".join(parts)


async def _candidate_assets(db: AsyncSession, org_id: UUID, matter_id: UUID) -> list[KnowledgeAsset]:
    return list(
        (
            await db.scalars(
                select(KnowledgeAsset).where(
                    KnowledgeAsset.organization_id == org_id,
                    KnowledgeAsset.source_matter_id == matter_id,
                )
            )
        ).all()
    )


async def find_similar_matters(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    limit: int = 10,
) -> dict:
    """Ranks the firm's other matters by how much their recorded substance
    overlaps this one's. The query matter itself is excluded."""
    query_matter = await db.get(Matter, matter_id)
    if not query_matter:
        raise HTTPException(404, "Matter not found")
    decision = await decide_matter_access(db, actor, matter_id, required=MatterAccessLevel.VIEW)
    if not decision.allowed:
        raise HTTPException(403, decision.reason)

    visible = await visible_matter_ids(db, actor)
    candidates = list(
        (
            await db.scalars(
                select(Matter)
                .where(
                    Matter.organization_id == actor.organization_id,
                    Matter.id.in_(visible) if visible else Matter.id.is_(None),
                )
                .options(selectinload(Matter.facts), selectinload(Matter.legal_drafts))
            )
        ).all()
    )
    candidates = [m for m in candidates if m.id != matter_id]

    # The query matter's own profile.
    query_facts = [f for f in query_matter.facts if f.status != FactStatus.REJECTED]
    query_issues = list(
        (await db.scalars(select(LitigationIssue).where(LitigationIssue.matter_id == matter_id))).all()
    )
    query_authorities = list(
        (
            await db.scalars(
                select(IssueAuthorityLink).where(
                    IssueAuthorityLink.issue_id.in_([i.id for i in query_issues]) if query_issues else IssueAuthorityLink.id.in_([])
                )
            )
        ).all()
    )
    query_drafts = list(
        (await db.scalars(select(LegalDraft).where(LegalDraft.matter_id == matter_id))).all()
    )
    query_assets = await _candidate_assets(db, actor.organization_id, matter_id)
    query_profile = _profile(
        query_matter, query_facts, query_issues, query_authorities, query_drafts, query_assets
    )

    profiles: list[str] = []
    detail: list[dict] = []
    for matter in candidates:
        facts = [f for f in matter.facts if f.status != FactStatus.REJECTED]
        issues = list(
            (await db.scalars(select(LitigationIssue).where(LitigationIssue.matter_id == matter.id))).all()
        )
        authorities = list(
            (
                await db.scalars(
                    select(IssueAuthorityLink).where(
                        IssueAuthorityLink.issue_id.in_([i.id for i in issues]) if issues else IssueAuthorityLink.id.in_([])
                    )
                )
            ).all()
        )
        drafts = list(
            (await db.scalars(select(LegalDraft).where(LegalDraft.matter_id == matter.id))).all()
        )
        assets = await _candidate_assets(db, actor.organization_id, matter.id)
        profiles.append(_profile(matter, facts, issues, authorities, drafts, assets))
        detail.append(
            {
                "matter": matter,
                "fact_count": len(facts),
                "issue_count": len(issues),
                "draft_count": len(drafts),
                "asset_count": len(assets),
            }
        )

    _, ranked = rank_knowledge(query_profile, profiles, limit=limit)
    results = []
    for item in ranked:
        info = detail[item.index]
        matter = info["matter"]
        viewable = True
        try:
            d = await decide_matter_access(db, actor, matter.id, required=MatterAccessLevel.VIEW)
            viewable = d.allowed
        except HTTPException:
            viewable = False
        if not viewable:
            results.append(
                {
                    "matter_id": str(matter.id),
                    "score": item.final_score,
                    "access_restricted": True,
                    "title": "Restricted matter",
                }
            )
            continue
        results.append(
            {
                "matter_id": str(matter.id),
                "score": item.final_score,
                "lexical_score": item.lexical_score,
                "title": matter.title,
                "status": matter.status.value,
                "court_name": matter.court_name,
                "case_number": matter.case_number,
                "closed": matter.status in {MatterStatus.CLOSED, MatterStatus.ARCHIVED},
                "fact_count": info["fact_count"],
                "issue_count": info["issue_count"],
                "draft_count": info["draft_count"],
                "snippet": item.snippet,
            }
        )
    return {"matter_id": str(matter_id), "result_count": len(results), "results": results}
