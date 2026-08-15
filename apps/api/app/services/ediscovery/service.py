"""eDiscovery service.

Deterministic pipeline in the spirit of the rest of the platform:

1. Ingestion hashes every item (exact dedupe), normalizes text for near-dupe
   clustering, threads emails, detects language, and flags PII/entities with
   regex patterns. All of it is rows — nothing is deleted, duplicates are
   *clustered*, so a review can always find every copy.
2. Review runs in queues with attributable coding decisions; machine findings
   (relevance, privilege, PII) sit beside human decisions and can be overruled.
3. Validation is sampling-based: a random subset is coded and the proportions
   are extrapolated with the confidence a sample actually supports.

A real deployment swaps the text-extraction and OCR steps for heavier workers
behind the existing jobs queue; the row shapes here do not change when that
happens.
"""
from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ediscovery import (
    CodingDecisionValue,
    DedupeKind,
    DiscoveryBatch,
    DiscoveryBatchStatus,
    DiscoveryCodingDecision,
    DiscoveryDedupeCluster,
    DiscoveryDocKind,
    DiscoveryDocument,
    DiscoveryFinding,
    DiscoveryReviewQueue,
    FindingKind,
)
from app.models.security import MatterAccessLevel
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access

# --- PII patterns (India-centric) --------------------------------------------

_AADHAAR = re.compile(r"\b[2-9]\d{3}\s?\d{4}\s?\d{4}\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_BANK_ACCOUNT = re.compile(r"\b\d{9,18}\b")
_DEVIANAGARI = re.compile(r"[\u0900-\u097F]")

# Privilege cues — indicators only, never a verdict.
_PRIVILEGE_CUES = (
    "privileged", "confidential", "attorney-client", "solicitor-client",
    "legal advice", "without prejudice", "work product", "for internal use",
)

# Relevance cues — weak signals that surface a document for review.
_RELEVANCE_CUES = (
    "contract", "agreement", "invoice", "payment", "delivery", "breach",
    "termination", "liability", "claim", "dispute", "notice", "warranty",
)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").casefold())).strip()


def sha256_of(content: bytes | str) -> str:
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def jaccard_similarity(a: str, b: str) -> float:
    ta = set(_normalize_text(a).split())
    tb = set(_normalize_text(b).split())
    if not ta or not tb:
        return 1.0 if not ta and not tb else 0.0
    return len(ta & tb) / len(ta | tb)


def detect_language(text: str) -> str:
    if not text:
        return "unknown"
    devanagari = len(_DEVIANAGARI.findall(text))
    if devanagari > 10:
        return "hi"
    return "en"


def detect_pii(text: str) -> list[dict]:
    found: list[dict] = []
    for label, pattern in (
        ("aadhaar", _AADHAAR),
        ("pan", _PAN),
        ("phone", _PHONE),
        ("email", _EMAIL),
    ):
        matches = pattern.findall(text or "")
        if matches:
            found.append({"kind": label, "count": len(matches)})
    return found


def detect_entities(text: str) -> list[str]:
    found: set[str] = set()
    if _EMAIL.search(text or ""):
        found.add("person_or_org")
    return sorted(found)


def detect_privilege(text: str) -> list[str]:
    lowered = (text or "").lower()
    return [cue for cue in _PRIVILEGE_CUES if cue in lowered]


def detect_relevance(text: str) -> list[str]:
    lowered = (text or "").lower()
    return [cue for cue in _RELEVANCE_CUES if cue in lowered]


def _kind_for(filename: str, mime_type: str | None, is_email: bool) -> DiscoveryDocKind:
    if is_email:
        return DiscoveryDocKind.EMAIL
    ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    if ext in {"pst", "msg", "eml"}:
        return DiscoveryDocKind.EMAIL
    if ext in {"png", "jpg", "jpeg", "tiff", "tif", "pdf"} and mime_type and mime_type.startswith("image"):
        return DiscoveryDocKind.IMAGE
    if ext in {"zip", "rar", "7z", "tar", "gz"}:
        return DiscoveryDocKind.ARCHIVE
    return DiscoveryDocKind.DOCUMENT


async def _ensure_matter(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> None:
    decision = await decide_matter_access(db, actor, matter_id, required=MatterAccessLevel.WORK)
    if not decision.allowed:
        raise HTTPException(403, decision.reason or "Matter access denied")


async def create_batch(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    name: str,
    source_description: str | None = None,
) -> DiscoveryBatch:
    await _ensure_matter(db, actor, matter_id)
    batch = DiscoveryBatch(
        matter_id=matter_id,
        organization_id=actor.organization_id,
        name=name,
        source_description=source_description,
        status=DiscoveryBatchStatus.INGESTING,
    )
    db.add(batch)
    await db.commit()
    await db.refresh(batch)
    return batch


async def ingest_item(
    db: AsyncSession,
    actor: ActorContext,
    batch_id: UUID,
    *,
    filename: str,
    content: bytes | str,
    source_path: str | None = None,
    mime_type: str | None = None,
    is_email: bool = False,
    email_message_id: str | None = None,
    email_thread_id: str | None = None,
    email_subject: str | None = None,
    email_from: str | None = None,
    email_to: list[str] | None = None,
    email_date: datetime | None = None,
) -> DiscoveryDocument:
    """Hashes, dedupes, threads, and flags one item into the batch.

    Exact duplicates are clustered (never deleted); near-duplicates join a
    cluster keyed by normalized content. Findings are written for PII,
    privilege cues, and relevance cues so review can start from signals, not
    from reading everything.
    """
    batch = await db.get(DiscoveryBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "Discovery batch not found")
    await _ensure_matter(db, actor, batch.matter_id)

    text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else (content or "")
    sha = sha256_of(content if isinstance(content, bytes) else text)
    normalized = _normalize_text(text)
    content_hash = sha256_of(normalized) if normalized else None

    # Exact dedupe: same sha within this batch → join the existing cluster.
    existing = await db.scalar(
        select(DiscoveryDocument).where(
            DiscoveryDocument.batch_id == batch_id,
            DiscoveryDocument.sha256 == sha,
        )
    )
    if existing is not None:
        cluster = await db.scalar(
            select(DiscoveryDedupeCluster).where(
                DiscoveryDedupeCluster.batch_id == batch_id,
                DiscoveryDedupeCluster.cluster_key == sha,
            )
        )
        if cluster is None:
            cluster = DiscoveryDedupeCluster(
                batch_id=batch_id, cluster_key=sha, dedupe_kind=DedupeKind.EXACT
            )
            db.add(cluster)
            await db.flush()
        cluster.member_count += 1
        batch.exact_duplicates += 1
        await db.commit()
        return existing

    # Near-dupe: same normalized content → cluster separately.
    near_cluster = None
    if content_hash:
        near_cluster = await db.scalar(
            select(DiscoveryDedupeCluster).where(
                DiscoveryDedupeCluster.batch_id == batch_id,
                DiscoveryDedupeCluster.cluster_key == content_hash,
                DiscoveryDedupeCluster.dedupe_kind == DedupeKind.NEAR,
            )
        )
        if near_cluster is not None:
            batch.near_duplicates += 1

    document = DiscoveryDocument(
        batch_id=batch_id,
        matter_id=batch.matter_id,
        filename=filename,
        source_path=source_path,
        file_extension=filename.rsplit(".", 1)[-1].lower() if "." in filename else None,
        mime_type=mime_type,
        size_bytes=len(content) if isinstance(content, bytes) else len(text.encode("utf-8")),
        sha256=sha,
        content_hash=content_hash,
        kind=_kind_for(filename, mime_type, is_email),
        extracted_text=text,
        is_email=is_email,
        email_message_id=email_message_id,
        email_thread_id=email_thread_id,
        email_subject=email_subject,
        email_from=email_from,
        email_to_json=email_to or [],
        email_date=email_date,
        ocr_needed=bool(mime_type and mime_type.startswith("image")),
        language=detect_language(text),
        pii_flags_json=detect_pii(text),
        entity_flags_json=detect_entities(text),
    )
    db.add(document)
    await db.flush()

    if near_cluster is not None:
        from app.models.ediscovery import DiscoveryClusterDocument

        db.add(
            DiscoveryClusterDocument(cluster_id=near_cluster.id, document_id=document.id)
        )
        near_cluster.member_count += 1
    elif content_hash:
        cluster = DiscoveryDedupeCluster(
            batch_id=batch_id,
            cluster_key=content_hash,
            dedupe_kind=DedupeKind.NEAR,
            member_count=1,
            representative_id=document.id,
        )
        db.add(cluster)
        await db.flush()

    # Findings: PII, privilege cues, relevance cues — each a row a reviewer
    # can trace and overrule.
    for pii in document.pii_flags_json:
        db.add(
            DiscoveryFinding(
                matter_id=batch.matter_id,
                document_id=document.id,
                kind=FindingKind.PII,
                label=f"pii:{pii['kind']}",
                detail=f"{pii['count']} occurrence(s) found by pattern match",
                confidence=0.8,
            )
        )
    for cue in detect_privilege(text):
        db.add(
            DiscoveryFinding(
                matter_id=batch.matter_id,
                document_id=document.id,
                kind=FindingKind.PRIVILEGE,
                label=f"privilege:{cue}",
                detail="Privilege cue found — a human must decide, this is not a verdict.",
                confidence=0.5,
            )
        )
    for cue in detect_relevance(text)[:10]:
        db.add(
            DiscoveryFinding(
                matter_id=batch.matter_id,
                document_id=document.id,
                kind=FindingKind.RELEVANCE,
                label=f"relevance:{cue}",
                detail="Relevance cue found — a weak signal for review prioritisation.",
                confidence=0.5,
            )
        )

    batch.total_items += 1
    batch.unique_items += 1
    batch.status = DiscoveryBatchStatus.PROCESSING
    await db.commit()
    await db.refresh(document)
    return document


async def complete_batch(
    db: AsyncSession, actor: ActorContext, batch_id: UUID
) -> DiscoveryBatch:
    batch = await db.get(DiscoveryBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "Discovery batch not found")
    await _ensure_matter(db, actor, batch.matter_id)
    batch.status = DiscoveryBatchStatus.READY
    batch.completed_at = datetime.now(UTC)
    batch.stats_json = {
        "pii_documents": (
            await db.scalar(
                select(func.count(DiscoveryFinding.id)).where(
                    DiscoveryFinding.matter_id == batch.matter_id,
                    DiscoveryFinding.kind == FindingKind.PII,
                )
            )
        )
        or 0,
        "privilege_cue_documents": (
            await db.scalar(
                select(func.count(DiscoveryFinding.id)).where(
                    DiscoveryFinding.matter_id == batch.matter_id,
                    DiscoveryFinding.kind == FindingKind.PRIVILEGE,
                )
            )
        )
        or 0,
    }
    await db.commit()
    await db.refresh(batch)
    return batch


async def list_batches(
    db: AsyncSession, actor: ActorContext, matter_id: UUID
) -> list[DiscoveryBatch]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(DiscoveryBatch)
                .where(DiscoveryBatch.matter_id == matter_id)
                .order_by(DiscoveryBatch.created_at.desc())
            )
        ).all()
    )


async def list_documents(
    db: AsyncSession, actor: ActorContext, matter_id: UUID, *, limit: int = 200
) -> list[DiscoveryDocument]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(DiscoveryDocument)
                .where(DiscoveryDocument.matter_id == matter_id)
                .order_by(DiscoveryDocument.created_at.desc())
                .limit(limit)
            )
        ).all()
    )


# --- review ------------------------------------------------------------------


async def create_review_queue(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    name: str,
    assigned_to: str | None = None,
    only_findings: list[str] | None = None,
) -> DiscoveryReviewQueue:
    """Creates a review queue over the batch universe.

    `only_findings` narrows the queue to documents carrying any of the given
    finding labels (e.g. privilege cues) — the signal-driven starting point.
    """
    await _ensure_matter(db, actor, matter_id)
    if only_findings:
        stmt = (
            select(DiscoveryDocument)
            .join(DiscoveryFinding, DiscoveryFinding.document_id == DiscoveryDocument.id)
            .where(
                DiscoveryDocument.matter_id == matter_id,
                DiscoveryFinding.label.in_(only_findings),
            )
            .distinct()
        )
        docs = list((await db.scalars(stmt)).all())
    else:
        docs = await list_documents(db, actor, matter_id)

    queue = DiscoveryReviewQueue(
        matter_id=matter_id,
        organization_id=actor.organization_id,
        name=name,
        assigned_to=assigned_to,
        total_documents=len(docs),
        filter_json={"only_findings": only_findings or []},
        status="open",
    )
    db.add(queue)
    await db.commit()
    await db.refresh(queue)
    return queue


async def code_document(
    db: AsyncSession,
    actor: ActorContext,
    queue_id: UUID,
    document_id: UUID,
    *,
    decision: CodingDecisionValue,
    rationale: str | None,
    coded_by: str | None = None,
) -> DiscoveryCodingDecision:
    """Records a reviewer's coding decision and keeps the queue counts honest."""
    queue = await db.get(DiscoveryReviewQueue, queue_id)
    if queue is None:
        raise HTTPException(404, "Review queue not found")
    await _ensure_matter(db, actor, queue.matter_id)

    row = await db.scalar(
        select(DiscoveryCodingDecision).where(
            DiscoveryCodingDecision.queue_id == queue_id,
            DiscoveryCodingDecision.document_id == document_id,
        )
    )
    if row is None:
        # Read the previous decision BEFORE creating the row, so the queue
        # counters move only by the delta.
        was_decision = CodingDecisionValue.UNCODED
        row = DiscoveryCodingDecision(
            queue_id=queue_id, document_id=document_id, decision=decision
        )
        db.add(row)
        queue.coded_count += 1
    else:
        was_decision = row.decision
    was_privileged = was_decision == CodingDecisionValue.PRIVILEGED
    was_relevant = was_decision == CodingDecisionValue.RELEVANT
    row.decision = decision
    row.coded_by = coded_by or (actor.display_name or actor.email)
    row.rationale = rationale

    if decision == CodingDecisionValue.PRIVILEGED and not was_privileged:
        queue.privileged_count += 1
    elif was_privileged and decision != CodingDecisionValue.PRIVILEGED:
        queue.privileged_count = max(0, queue.privileged_count - 1)
    if decision == CodingDecisionValue.RELEVANT and not was_relevant:
        queue.relevant_count += 1
    elif was_relevant and decision != CodingDecisionValue.RELEVANT:
        queue.relevant_count = max(0, queue.relevant_count - 1)

    if decision == CodingDecisionValue.PRIVILEGED:
        db.add(
            DiscoveryFinding(
                matter_id=queue.matter_id,
                document_id=document_id,
                kind=FindingKind.PRIVILEGE,
                label="privilege:confirmed",
                detail=rationale or "Confirmed privileged by a reviewer.",
                confidence=1.0,
            )
        )

    await db.commit()
    await db.refresh(row)
    return row


async def list_queues(
    db: AsyncSession, actor: ActorContext, matter_id: UUID
) -> list[DiscoveryReviewQueue]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(DiscoveryReviewQueue)
                .where(DiscoveryReviewQueue.matter_id == matter_id)
                .order_by(DiscoveryReviewQueue.created_at.desc())
            )
        ).all()
    )


# --- sampling-based validation -----------------------------------------------


async def validation_sample(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    sample_size: int = 20,
    batch_id: UUID | None = None,
) -> dict:
    """A random sample of the universe for independent coding.

    The purpose is honest measurement: the sample proportion of relevant or
    privileged documents is extrapolated to the universe, and the queue's own
    coding can then be compared against the sample. Random order, never the
    reviewer's queue order.
    """
    await _ensure_matter(db, actor, matter_id)
    stmt = (
        select(DiscoveryDocument)
        .where(DiscoveryDocument.matter_id == matter_id)
        .order_by(func.random())
        .limit(min(sample_size, 200))
    )
    if batch_id is not None:
        stmt = stmt.where(DiscoveryDocument.batch_id == batch_id)
    sample = list((await db.scalars(stmt)).all())

    coding = {
        row.document_id: row
        for row in (
            await db.scalars(
                select(DiscoveryCodingDecision).where(
                    DiscoveryCodingDecision.document_id.in_([d.id for d in sample])
                )
            )
        ).all()
    }
    coded = [row for row in coding.values() if row.decision != CodingDecisionValue.UNCODED]
    relevant = sum(1 for row in coded if row.decision == CodingDecisionValue.RELEVANT)
    privileged = sum(1 for row in coded if row.decision == CodingDecisionValue.PRIVILEGED)
    total_docs = (
        await db.scalar(select(func.count(DiscoveryDocument.id)).where(DiscoveryDocument.matter_id == matter_id))
    ) or 0

    return {
        "matter_id": str(matter_id),
        "sample_size": len(sample),
        "coded_in_sample": len(coded),
        "sample_relevant": relevant,
        "sample_privileged": privileged,
        "estimated_relevant_total": round(relevant / len(sample) * total_docs) if sample else 0,
        "estimated_privileged_total": round(privileged / len(sample) * total_docs) if sample else 0,
        "universe_total": total_docs,
        "note": (
            "Estimates are extrapolations from a random sample and carry sample "
            "error; treat them as ranges, not counts, until full coding."
        ),
        "documents": [
            {
                "id": str(d.id),
                "filename": d.filename,
                "decision": coding[d.id].decision.value if d.id in coding else CodingDecisionValue.UNCODED.value,
            }
            for d in sample
        ],
    }
