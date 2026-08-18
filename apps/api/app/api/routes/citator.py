from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.citator import TreatmentKind
from app.services.citator import service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/citator", tags=["citator"])


class TreatmentReview(BaseModel):
    """A lawyer's ruling on one extracted treatment."""

    accepted: bool
    corrected_treatment: TreatmentKind | None = None
    note: str | None = Field(default=None, max_length=2000)


class ManualTreatment(BaseModel):
    citation_id: UUID
    treatment: TreatmentKind
    note: str | None = Field(default=None, max_length=2000)


@router.get("/judgments/{judgment_id}/health")
async def judgment_health(
    judgment_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Can this judgment still be cited?

    `unknown` means no later judgment in the corpus has been recorded as
    treating it — an absence of evidence, not a clean bill of health. The
    unverified count says how much of the answer is machine-derived and still
    waiting on a lawyer.
    """
    return await service.authority_health(db, judgment_id)


@router.get("/judgments/{judgment_id}/treatments")
async def judgment_treatments(
    judgment_id: UUID,
    include_rejected: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=500),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Every later judgment recorded as treating this one, newest first.

    Each row carries the paragraph number and the sentence quoted verbatim, so
    the lawyer reads what the court wrote rather than trusting the label.
    """
    return await service.treatment_history(
        db, judgment_id, include_rejected=include_rejected, limit=limit
    )


@router.post("/judgments/{judgment_id}/extract")
async def extract_treatments(
    judgment_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Read treatments out of this citing judgment's resolved citations.

    Deterministic and idempotent. Treatments a lawyer has verified or rejected
    are left alone — their ruling outranks the extractor permanently.
    """
    return await service.extract_for_judgment(db, judgment_id)


@router.get("/review")
async def review_queue(
    limit: int = Query(default=100, ge=1, le=500),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Extracted treatments awaiting a lawyer, most consequential first — an
    unreviewed `overruled` before an unreviewed `distinguished`."""
    return await service.pending_review(db, limit=limit)


@router.patch("/treatments/{treatment_id}/review")
async def review_treatment(
    treatment_id: UUID,
    payload: TreatmentReview,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Accept, correct or reject one extracted treatment.

    Rejection keeps the row and flags it, so the next extraction run does not
    re-derive the same misreading.
    """
    treatment = await service.review_treatment(
        db,
        actor,
        treatment_id,
        accepted=payload.accepted,
        corrected_treatment=payload.corrected_treatment,
        note=payload.note,
    )
    return {
        "treatment_id": str(treatment.id),
        "treatment": treatment.treatment.value,
        "verified": treatment.verified,
        "rejected": treatment.rejected,
        "verified_by": treatment.verified_by,
    }


@router.post("/treatments")
async def record_treatment(
    payload: ManualTreatment,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Record treatment the extractor did not find. Stored as the lawyer's own
    claim, verified from the moment it is written."""
    treatment = await service.record_manual_treatment(
        db,
        actor,
        citation_id=payload.citation_id,
        treatment=payload.treatment,
        note=payload.note,
    )
    return {
        "treatment_id": str(treatment.id),
        "treatment": treatment.treatment.value,
        "source": treatment.source.value,
        "verified": treatment.verified,
    }


@router.get("/summary")
async def summary(
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Citator coverage: how much is machine-derived, how much confirmed."""
    return await service.corpus_summary(db)
