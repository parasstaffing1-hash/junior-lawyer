"""Citator service: derive treatments, roll them up, let a lawyer correct them.

The extractor reads one paragraph. This turns that into stored history over the
whole corpus, and answers the question a lawyer actually asks: *can I still
cite this?*

Two rules shape the design.

A lawyer's judgment outranks the extractor permanently. A treatment a lawyer
verified is never silently rewritten by a later run, and one they rejected is
never re-derived — the rejection is remembered rather than the row deleted.

Silence is not approval. A judgment nothing has cited yet is `UNKNOWN`, not
`GOOD`. Reporting an unexamined authority as healthy is the one failure mode
that would actively mislead.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.citator import (
    NEGATIVE_TREATMENTS,
    POSITIVE_TREATMENTS,
    AuthorityHealth,
    JudgmentAuthorityStatus,
    JudgmentTreatment,
    TreatmentKind,
    TreatmentSource,
)
from app.models.legal_corpus import (
    CitationResolutionStatus,
    Judgment,
    JudgmentCitation,
    JudgmentParagraph,
)
from app.services.citator.extract import extract_treatment
from app.services.security.context import ActorContext


async def _judgment_or_404(db: AsyncSession, judgment_id: UUID) -> Judgment:
    judgment = await db.get(Judgment, judgment_id)
    if not judgment:
        raise HTTPException(404, "Judgment not found")
    return judgment


async def extract_for_judgment(db: AsyncSession, citing_judgment_id: UUID) -> dict:
    """Read treatments out of one citing judgment's resolved citations.

    Only resolved citations are considered: an unresolved citation has no
    cited judgment to attach a treatment to. Re-running is safe and idempotent
    — an existing row is updated in place unless a lawyer has touched it.
    """
    await _judgment_or_404(db, citing_judgment_id)
    citations = list(
        (
            await db.scalars(
                select(JudgmentCitation).where(
                    JudgmentCitation.citing_judgment_id == citing_judgment_id,
                    JudgmentCitation.cited_judgment_id.is_not(None),
                    JudgmentCitation.status == CitationResolutionStatus.RESOLVED,
                )
            )
        ).all()
    )

    created = updated = skipped = neutral = 0
    touched_cited_ids: set[UUID] = set()

    for citation in citations:
        paragraph = (
            await db.get(JudgmentParagraph, citation.paragraph_id)
            if citation.paragraph_id
            else None
        )
        if paragraph is None or not paragraph.text:
            continue

        reading = extract_treatment(paragraph.text, citation_text=citation.raw_citation)

        existing = await db.scalar(
            select(JudgmentTreatment).where(JudgmentTreatment.citation_id == citation.id)
        )
        if existing is not None and (existing.verified or existing.rejected):
            # A lawyer has ruled on this one. Their call stands.
            skipped += 1
            continue

        if reading.rule_code is None:
            # Nothing unambiguous. Record no claim rather than a CITED row
            # that would dilute the counts — but if a previous run wrote one,
            # remove it, because the text no longer supports it.
            neutral += 1
            if existing is not None:
                await db.delete(existing)
                touched_cited_ids.add(citation.cited_judgment_id)
            continue

        if existing is None:
            db.add(
                JudgmentTreatment(
                    citation_id=citation.id,
                    citing_judgment_id=citing_judgment_id,
                    cited_judgment_id=citation.cited_judgment_id,
                    treatment=reading.treatment,
                    source=TreatmentSource.EXTRACTED,
                    paragraph_id=paragraph.id,
                    paragraph_number=paragraph.paragraph_number,
                    evidence_quote=reading.evidence_quote,
                    rule_code=reading.rule_code,
                    confidence=reading.confidence,
                )
            )
            created += 1
        else:
            existing.treatment = reading.treatment
            existing.paragraph_id = paragraph.id
            existing.paragraph_number = paragraph.paragraph_number
            existing.evidence_quote = reading.evidence_quote
            existing.rule_code = reading.rule_code
            existing.confidence = reading.confidence
            updated += 1
        touched_cited_ids.add(citation.cited_judgment_id)

    await db.flush()
    for cited_id in touched_cited_ids:
        if cited_id:
            await recompute_status(db, cited_id)
    await db.commit()

    return {
        "citing_judgment_id": str(citing_judgment_id),
        "citations_considered": len(citations),
        "treatments_created": created,
        "treatments_updated": updated,
        "left_to_lawyer": skipped,
        "no_treatment_found": neutral,
        "authorities_refreshed": len(touched_cited_ids),
    }


def _health_for(
    *, overruled: int, negative: int, positive: int, total: int
) -> tuple[AuthorityHealth, str]:
    """The one-line standing, and why.

    Overruling is not outvoted by popularity: one recorded overruling makes the
    authority OVERRULED however many later cases followed it, because a lawyer
    citing it needs to see that first.
    """
    if total == 0:
        return (
            AuthorityHealth.UNKNOWN,
            "No later judgment in the corpus has been recorded as treating this case. "
            "That is an absence of evidence, not a clean bill of health.",
        )
    if overruled:
        return (
            AuthorityHealth.OVERRULED,
            f"Recorded as overruled by {overruled} later judgment(s). Verify before citing.",
        )
    if negative and positive == 0:
        return (
            AuthorityHealth.NEGATIVE,
            f"{negative} later judgment(s) treated this case negatively and none positively.",
        )
    if negative:
        return (
            AuthorityHealth.CAUTION,
            f"Mixed treatment: {positive} positive, {negative} negative across {total} recorded.",
        )
    return (
        AuthorityHealth.GOOD,
        f"{positive} later judgment(s) treated this case positively, none negatively.",
    )


async def recompute_status(db: AsyncSession, judgment_id: UUID) -> JudgmentAuthorityStatus:
    """Rebuild one judgment's rolled-up standing from its treatments.

    Rejected treatments are excluded: a lawyer said the extractor misread the
    paragraph, so it must not count toward the total.
    """
    treatments = list(
        (
            await db.scalars(
                select(JudgmentTreatment).where(
                    JudgmentTreatment.cited_judgment_id == judgment_id,
                    JudgmentTreatment.rejected.is_(False),
                )
            )
        ).all()
    )
    overruled = sum(1 for t in treatments if t.treatment is TreatmentKind.OVERRULED)
    negative = sum(1 for t in treatments if t.treatment in NEGATIVE_TREATMENTS)
    positive = sum(1 for t in treatments if t.treatment in POSITIVE_TREATMENTS)
    verified = sum(1 for t in treatments if t.verified)
    health, summary = _health_for(
        overruled=overruled, negative=negative, positive=positive, total=len(treatments)
    )

    status = await db.scalar(
        select(JudgmentAuthorityStatus).where(JudgmentAuthorityStatus.judgment_id == judgment_id)
    )
    if status is None:
        status = JudgmentAuthorityStatus(judgment_id=judgment_id)
        db.add(status)
    status.health = health
    status.treatment_count = len(treatments)
    status.positive_count = positive
    status.negative_count = negative
    status.overruled_count = overruled
    status.verified_count = verified
    status.summary = summary
    status.last_treatment_date = max((t.created_at for t in treatments), default=None)
    await db.flush()
    return status


async def authority_health(db: AsyncSession, judgment_id: UUID) -> dict:
    """The 'can I still cite this?' answer, with the evidence behind it."""
    judgment = await _judgment_or_404(db, judgment_id)
    status = await db.scalar(
        select(JudgmentAuthorityStatus).where(JudgmentAuthorityStatus.judgment_id == judgment_id)
    )
    if status is None:
        status = await recompute_status(db, judgment_id)
        await db.commit()
    return {
        "judgment_id": str(judgment_id),
        "case_title": judgment.case_title,
        "neutral_citation": judgment.neutral_citation,
        "health": status.health.value,
        "summary": status.summary,
        "treatment_count": status.treatment_count,
        "positive_count": status.positive_count,
        "negative_count": status.negative_count,
        "overruled_count": status.overruled_count,
        "verified_count": status.verified_count,
        # Stated plainly so a caller cannot mistake machine output for a
        # lawyer's confirmation.
        "unverified_count": status.treatment_count - status.verified_count,
    }


async def treatment_history(
    db: AsyncSession, judgment_id: UUID, *, include_rejected: bool = False, limit: int = 200
) -> list[dict]:
    """Every recorded treatment of this judgment, newest citing case first."""
    await _judgment_or_404(db, judgment_id)
    stmt = select(JudgmentTreatment).where(JudgmentTreatment.cited_judgment_id == judgment_id)
    if not include_rejected:
        stmt = stmt.where(JudgmentTreatment.rejected.is_(False))
    treatments = list((await db.scalars(stmt.limit(limit))).all())

    citing_ids = {t.citing_judgment_id for t in treatments}
    citing = {
        row.id: row
        for row in (
            await db.scalars(select(Judgment).where(Judgment.id.in_(citing_ids)))
        ).all()
    } if citing_ids else {}

    rows = []
    for treatment in treatments:
        source_case = citing.get(treatment.citing_judgment_id)
        rows.append(
            {
                "treatment_id": str(treatment.id),
                "treatment": treatment.treatment.value,
                "source": treatment.source.value,
                "citing_judgment_id": str(treatment.citing_judgment_id),
                "citing_case_title": source_case.case_title if source_case else None,
                "citing_court": source_case.court_name if source_case else None,
                "citing_court_level": source_case.court_level.value if source_case else None,
                "citing_decision_date": source_case.decision_date.isoformat()
                if source_case and source_case.decision_date
                else None,
                "paragraph_number": treatment.paragraph_number,
                "evidence_quote": treatment.evidence_quote,
                "rule_code": treatment.rule_code,
                "confidence": treatment.confidence,
                "verified": treatment.verified,
                "verified_by": treatment.verified_by,
                "rejected": treatment.rejected,
                "review_note": treatment.review_note,
            }
        )
    rows.sort(key=lambda r: (r["citing_decision_date"] or ""), reverse=True)
    return rows


async def review_treatment(
    db: AsyncSession,
    actor: ActorContext,
    treatment_id: UUID,
    *,
    accepted: bool,
    corrected_treatment: TreatmentKind | None = None,
    note: str | None = None,
) -> JudgmentTreatment:
    """A lawyer's ruling on one extracted treatment.

    Accepting marks it verified. Rejecting keeps the row and flags it, so the
    next extraction run does not re-derive the same misreading. A correction
    both fixes the value and marks it verified — it is now a human's claim.
    """
    treatment = await db.get(JudgmentTreatment, treatment_id)
    if not treatment:
        raise HTTPException(404, "Treatment not found")

    if accepted:
        if corrected_treatment is not None:
            treatment.treatment = corrected_treatment
            treatment.source = TreatmentSource.MANUAL
            treatment.confidence = 1.0
        treatment.verified = True
        treatment.rejected = False
        treatment.verified_by = actor.display_name
        treatment.verified_at = datetime.now(UTC)
    else:
        treatment.rejected = True
        treatment.verified = False
        treatment.verified_by = actor.display_name
        treatment.verified_at = datetime.now(UTC)
    treatment.review_note = note

    await db.flush()
    await recompute_status(db, treatment.cited_judgment_id)
    await db.commit()
    await db.refresh(treatment)
    return treatment


async def record_manual_treatment(
    db: AsyncSession,
    actor: ActorContext,
    *,
    citation_id: UUID,
    treatment: TreatmentKind,
    note: str | None = None,
) -> JudgmentTreatment:
    """A lawyer records treatment the extractor did not find."""
    citation = await db.get(JudgmentCitation, citation_id)
    if not citation:
        raise HTTPException(404, "Citation not found")
    if not citation.cited_judgment_id:
        raise HTTPException(409, "This citation is unresolved; there is no authority to treat")

    row = await db.scalar(
        select(JudgmentTreatment).where(JudgmentTreatment.citation_id == citation_id)
    )
    if row is None:
        row = JudgmentTreatment(
            citation_id=citation.id,
            citing_judgment_id=citation.citing_judgment_id,
            cited_judgment_id=citation.cited_judgment_id,
        )
        db.add(row)
    paragraph = (
        await db.get(JudgmentParagraph, citation.paragraph_id) if citation.paragraph_id else None
    )
    row.treatment = treatment
    row.source = TreatmentSource.MANUAL
    row.confidence = 1.0
    row.verified = True
    row.rejected = False
    row.verified_by = actor.display_name
    row.verified_at = datetime.now(UTC)
    row.review_note = note
    row.rule_code = None
    if paragraph is not None:
        row.paragraph_id = paragraph.id
        row.paragraph_number = paragraph.paragraph_number
        row.evidence_quote = (paragraph.text or "")[:1200]

    await db.flush()
    await recompute_status(db, citation.cited_judgment_id)
    await db.commit()
    await db.refresh(row)
    return row


async def pending_review(db: AsyncSession, *, limit: int = 100) -> list[dict]:
    """Extracted treatments awaiting a lawyer, most consequential first.

    Ordered by severity rather than recency: an unreviewed `overruled` is the
    one a firm most needs to confirm or kill.
    """
    treatments = list(
        (
            await db.scalars(
                select(JudgmentTreatment).where(
                    JudgmentTreatment.source == TreatmentSource.EXTRACTED,
                    JudgmentTreatment.verified.is_(False),
                    JudgmentTreatment.rejected.is_(False),
                )
            )
        ).all()
    )
    severity = {
        TreatmentKind.OVERRULED: 0,
        TreatmentKind.NOT_FOLLOWED: 1,
        TreatmentKind.DOUBTED: 2,
        TreatmentKind.DISTINGUISHED: 3,
    }
    treatments.sort(key=lambda t: (severity.get(t.treatment, 9), -t.confidence))
    return [
        {
            "treatment_id": str(t.id),
            "treatment": t.treatment.value,
            "cited_judgment_id": str(t.cited_judgment_id),
            "citing_judgment_id": str(t.citing_judgment_id),
            "paragraph_number": t.paragraph_number,
            "evidence_quote": t.evidence_quote,
            "rule_code": t.rule_code,
            "confidence": t.confidence,
        }
        for t in treatments[:limit]
    ]


async def corpus_summary(db: AsyncSession) -> dict:
    """Citator coverage across the corpus — how much is machine-derived and
    how much a lawyer has actually confirmed."""
    total_treatments = await db.scalar(select(func.count(JudgmentTreatment.id))) or 0
    verified = (
        await db.scalar(
            select(func.count(JudgmentTreatment.id)).where(JudgmentTreatment.verified.is_(True))
        )
        or 0
    )
    rejected = (
        await db.scalar(
            select(func.count(JudgmentTreatment.id)).where(JudgmentTreatment.rejected.is_(True))
        )
        or 0
    )
    by_health: dict[str, int] = {}
    for health in AuthorityHealth:
        by_health[health.value] = (
            await db.scalar(
                select(func.count(JudgmentAuthorityStatus.id)).where(
                    JudgmentAuthorityStatus.health == health
                )
            )
            or 0
        )
    return {
        "treatments": total_treatments,
        "verified": verified,
        "rejected": rejected,
        "awaiting_review": total_treatments - verified - rejected,
        "authorities_by_health": by_health,
    }
