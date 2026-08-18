"""Citator: how later courts have treated a judgment.

A treatment is a claim about precedent — that a case was followed, doubted or
overruled — and a wrong one is not a UX annoyance. A lawyer who relies on an
authority this system called good law, when a later bench overruled it, has a
professional problem. So every row here carries the evidence it was derived
from: the citing judgment, the paragraph, and the sentence quoted verbatim.

Nothing is asserted as fact on extraction. A machine-derived treatment is
`verified=False` until a lawyer confirms it, and the API says which is which.
That is the same posture the rest of the product takes towards machine output.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class TreatmentKind(StrEnum):
    """What the later court did with the earlier case.

    Ordered from most supportive to most destructive. The vocabulary is the
    one Indian practice actually uses; `CITED` is the honest default when a
    case is referred to without the court saying anything about its standing.
    """

    FOLLOWED = "followed"
    APPROVED = "approved"
    RELIED_ON = "relied_on"
    CITED = "cited"
    EXPLAINED = "explained"
    DISTINGUISHED = "distinguished"
    DOUBTED = "doubted"
    NOT_FOLLOWED = "not_followed"
    OVERRULED = "overruled"


#: Treatments that damage an authority's standing. Kept here rather than in the
#: service so the API, the health signal and any future consumer agree on what
#: "negative" means.
NEGATIVE_TREATMENTS = frozenset(
    {
        TreatmentKind.DISTINGUISHED,
        TreatmentKind.DOUBTED,
        TreatmentKind.NOT_FOLLOWED,
        TreatmentKind.OVERRULED,
    }
)

#: Treatments that strengthen it.
POSITIVE_TREATMENTS = frozenset(
    {TreatmentKind.FOLLOWED, TreatmentKind.APPROVED, TreatmentKind.RELIED_ON}
)


class TreatmentSource(StrEnum):
    #: Derived by the deterministic extractor from the citing paragraph.
    EXTRACTED = "extracted"
    #: Recorded by a lawyer directly.
    MANUAL = "manual"


class AuthorityHealth(StrEnum):
    """The one-line answer to 'can I still cite this?'.

    `UNKNOWN` is a real answer and the default: a judgment nothing in the
    corpus has cited yet has no recorded treatment, and saying so is honest.
    Silence is not the same as approval.
    """

    GOOD = "good"
    CAUTION = "caution"
    NEGATIVE = "negative"
    OVERRULED = "overruled"
    UNKNOWN = "unknown"


class JudgmentTreatment(Base, UUIDMixin, TimestampMixin):
    """One later court's treatment of one earlier judgment."""

    __tablename__ = "judgment_treatments"
    __table_args__ = (
        # One treatment per citation occurrence. Re-running the extractor
        # updates the row rather than stacking duplicates.
        UniqueConstraint("citation_id", name="uq_judgment_treatment_citation"),
    )

    #: The citation occurrence this treatment was read from. Deleting the
    #: citation deletes the treatment: without its evidence the claim is not
    #: something this product is willing to keep.
    citation_id: Mapped[UUID] = mapped_column(
        ForeignKey("judgment_citations.id", ondelete="CASCADE"), index=True
    )
    citing_judgment_id: Mapped[UUID] = mapped_column(
        ForeignKey("judgments.id", ondelete="CASCADE"), index=True
    )
    cited_judgment_id: Mapped[UUID] = mapped_column(
        ForeignKey("judgments.id", ondelete="CASCADE"), index=True
    )
    treatment: Mapped[TreatmentKind] = mapped_column(
        Enum(TreatmentKind, native_enum=False), default=TreatmentKind.CITED, index=True
    )
    source: Mapped[TreatmentSource] = mapped_column(
        Enum(TreatmentSource, native_enum=False), default=TreatmentSource.EXTRACTED, index=True
    )

    # --- evidence -----------------------------------------------------------
    #: The paragraph the treatment was read from, and its number as published.
    paragraph_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("judgment_paragraphs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    paragraph_number: Mapped[str | None] = mapped_column(String(60))
    #: The sentence, quoted verbatim. This is what a lawyer reads to check the
    #: call, so it is stored rather than recomputed — the source text may later
    #: be re-imported and change.
    evidence_quote: Mapped[str] = mapped_column(Text, default="")
    #: Which rule fired, so a bad pattern can be traced and retired.
    rule_code: Mapped[str | None] = mapped_column(String(80), index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    # --- review -------------------------------------------------------------
    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    verified_by: Mapped[str | None] = mapped_column(String(200))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Set when a lawyer rejects the extractor's reading. The row is kept, not
    #: deleted, so the same wrong call is not re-derived on the next run.
    rejected: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    review_note: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    citation = relationship("JudgmentCitation")
    citing_judgment = relationship("Judgment", foreign_keys=[citing_judgment_id])
    cited_judgment = relationship("Judgment", foreign_keys=[cited_judgment_id])


class JudgmentAuthorityStatus(Base, UUIDMixin, TimestampMixin):
    """The rolled-up standing of one judgment, recomputed from its treatments.

    This is a cache of an aggregation, not a second source of truth: it is
    rebuilt from `judgment_treatments` and never edited directly. It exists so
    a citation check is one indexed read rather than a scan of every citing
    case.
    """

    __tablename__ = "judgment_authority_status"
    __table_args__ = (
        UniqueConstraint("judgment_id", name="uq_judgment_authority_status_judgment"),
    )

    judgment_id: Mapped[UUID] = mapped_column(
        ForeignKey("judgments.id", ondelete="CASCADE"), index=True
    )
    health: Mapped[AuthorityHealth] = mapped_column(
        Enum(AuthorityHealth, native_enum=False), default=AuthorityHealth.UNKNOWN, index=True
    )
    treatment_count: Mapped[int] = mapped_column(Integer, default=0)
    positive_count: Mapped[int] = mapped_column(Integer, default=0)
    negative_count: Mapped[int] = mapped_column(Integer, default=0)
    #: Counted separately: one overruling by a larger bench outweighs any
    #: number of cases that followed it.
    overruled_count: Mapped[int] = mapped_column(Integer, default=0)
    #: How many of the treatments behind this status a lawyer has confirmed.
    verified_count: Mapped[int] = mapped_column(Integer, default=0)
    last_treatment_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Human-readable reason for the health value, built at recompute time.
    summary: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    judgment = relationship("Judgment")
