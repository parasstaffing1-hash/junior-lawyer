"""Due-diligence data room service.

A room holds the documents uploaded against a matter. Ingestion dedupes by
content hash, the red-flag pass is deterministic keyword/pattern rules (no LLM
in the critical path), and Q&A answers from the room's own text — a model when
one is configured and opted in, otherwise a source-quoted keyword answer. Red
flags are findings a lawyer reviews; nothing here renders a verdict.
"""
from __future__ import annotations

import hashlib
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai import AITaskType
from app.models.diligence import DataRoom, DataRoomDocument, DataRoomStatus
from app.models.security import MatterAccessLevel
from app.schemas.ai import AIReasoningRequest
from app.services.ai import service as ai_service
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access


def sha256_of(content: bytes | str) -> str:
    return hashlib.sha256(content if isinstance(content, bytes) else content.encode()).hexdigest()


async def _ensure_matter(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> None:
    decision = await decide_matter_access(db, actor, matter_id, required=MatterAccessLevel.WORK)
    if not decision.allowed:
        raise HTTPException(status_code=403, detail=decision.reason)


async def _get_room(db: AsyncSession, actor: ActorContext, room_id: UUID) -> DataRoom:
    row = await db.get(DataRoom, room_id)
    if row is None or row.organization_id != actor.organization_id:
        raise HTTPException(status_code=404, detail="Data room not found")
    return row


# --- red-flag checklist ------------------------------------------------------


_PII_PATTERNS: list[tuple[str, str, re.Pattern]] = [
    ("aadhaar", "Aadhaar number", re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")),
    ("pan", "PAN number", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("phone", "Phone number", re.compile(r"\b(?:\+?91[\s-]?)?[6-9]\d{9}\b")),
    ("email", "Email address", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]{2,}\b")),
    ("gstin", "GSTIN", re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\d[Z][0-9A-Z]\b")),
]

_PLACEHOLDER_PATTERN = re.compile(
    r"\b(?:tbd|t\.b\.d\.|to be decided|to be filled|to be determined|lorem ipsum|nil|na|n\/a)\b",
    re.IGNORECASE,
)
_AMOUNT_PATTERN = re.compile(
    r"(?:rs\.?|₹|inr|rupees)\s*([\d,]+(?:\.\d{1,2})?)", re.IGNORECASE
)
_CLAUSE_PATTERNS: list[tuple[str, str, re.Pattern, float]] = [
    ("penalty", "Penalty / liquidated damages clause", re.compile(r"liquidated damages|penalty clause|penal (?:interest|clause)", re.IGNORECASE), 0.9),
    ("personal_guarantee", "Personal guarantee / indemnity", re.compile(r"personal guarantee|indemnif|guarantor", re.IGNORECASE), 0.85),
    ("non_compete", "Non-compete restriction", re.compile(r"non[- ]compete|non[- ]solicit", re.IGNORECASE), 0.9),
    ("confidentiality", "Confidentiality clause", re.compile(r"confidentiality|non[- ]disclosure", re.IGNORECASE), 0.8),
    ("termination", "Termination / expiry terms", re.compile(r"terminat|expir(?:y|ation)|effective (?:date|period)", re.IGNORECASE), 0.75),
    ("assignment", "Assignment restriction", re.compile(r"shall not assign|no assignment|assignment of (?:this )?agreement", re.IGNORECASE), 0.8),
    ("governing_law", "Governing law / jurisdiction", re.compile(r"governing law|jurisdiction of|dispute resolution", re.IGNORECASE), 0.8),
]


def red_flags_for(text: str, filename: str = "") -> list[dict]:
    """Deterministic red-flag pass. Every finding carries its kind, a label,
    and the snippet that triggered it — a lawyer reads the source, never just
    the flag."""
    flags: list[dict] = []

    for kind, label, pattern in _PII_PATTERNS:
        for match in pattern.finditer(text or ""):
            flags.append(
                {
                    "kind": kind,
                    "label": label,
                    "detail": f"Found in {filename or 'document'}",
                    "confidence": 0.95,
                    "snippet": text[max(0, match.start() - 60): match.end() + 60].strip(),
                }
            )
    if _PLACEHOLDER_PATTERN.search(text or ""):
        flags.append(
            {
                "kind": "placeholder",
                "label": "Unfilled placeholder",
                "detail": "TBD / to-be-filled markers remain in the document",
                "confidence": 0.8,
                "snippet": _PLACEHOLDER_PATTERN.search(text).group(0),
            }
        )
    amounts = {m.group(1).replace(",", "") for m in _AMOUNT_PATTERN.finditer(text or "")}
    if len(amounts) >= 2:
        flags.append(
            {
                "kind": "conflicting_amounts",
                "label": "Multiple distinct amounts",
                "detail": f"Documents figures: {', '.join(sorted(amounts)[:6])}",
                "confidence": 0.7,
                "snippet": ", ".join(sorted(amounts)[:6]),
            }
        )
    for kind, label, pattern, confidence in _CLAUSE_PATTERNS:
        match = pattern.search(text or "")
        if match:
            flags.append(
                {
                    "kind": kind,
                    "label": label,
                    "detail": f"'{match.group(0)}' appears in the text",
                    "confidence": confidence,
                    "snippet": text[max(0, match.start() - 80): match.end() + 80].strip(),
                }
            )
    return flags[:40]


# --- persistence -------------------------------------------------------------


async def create_room(
    db: AsyncSession, actor: ActorContext, *, matter_id: UUID, name: str
) -> DataRoom:
    await _ensure_matter(db, actor, matter_id)
    row = DataRoom(
        organization_id=actor.organization_id,
        matter_id=matter_id,
        name=name,
        status=DataRoomStatus.OPEN,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def list_rooms(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> list[DataRoom]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(DataRoom)
                .where(DataRoom.matter_id == matter_id, DataRoom.organization_id == actor.organization_id)
                .order_by(DataRoom.created_at.desc())
            )
        ).all()
    )


async def get_room(db: AsyncSession, actor: ActorContext, room_id: UUID) -> DataRoom:
    return await _get_room(db, actor, room_id)


async def ingest_document(
    db: AsyncSession,
    actor: ActorContext,
    room_id: UUID,
    *,
    filename: str,
    content: str,
) -> DataRoomDocument:
    """Adds one document to the room. Exact duplicates are folded — the
    existing row is returned, so re-uploading a file never doubles the room."""
    room = await _get_room(db, actor, room_id)
    await _ensure_matter(db, actor, room.matter_id)
    sha = sha256_of(content)
    existing = await db.scalar(
        select(DataRoomDocument).where(
            DataRoomDocument.room_id == room.id,
            DataRoomDocument.sha256 == sha,
        )
    )
    if existing is not None:
        return existing
    flags = red_flags_for(content, filename)
    language = "hi" if re.search(r"[\u0900-\u097F]", content) else "en"
    row = DataRoomDocument(
        room_id=room.id,
        matter_id=room.matter_id,
        filename=filename,
        sha256=sha,
        content_text=content,
        language=language,
        red_flags_json=flags,
        findings_count=len(flags),
        metadata_json={"source": "manual_upload"},
    )
    db.add(row)
    await db.flush()
    await _refresh_room_summary(db, room)
    await db.commit()
    await db.refresh(row)
    return row


async def list_documents(
    db: AsyncSession, actor: ActorContext, room_id: UUID
) -> list[DataRoomDocument]:
    await _get_room(db, actor, room_id)
    return list(
        (
            await db.scalars(
                select(DataRoomDocument)
                .where(DataRoomDocument.room_id == room_id)
                .order_by(DataRoomDocument.created_at)
            )
        ).all()
    )


async def _refresh_room_summary(db: AsyncSession, room: DataRoom) -> None:
    count = int(
        await db.scalar(
            select(func.count(DataRoomDocument.id)).where(DataRoomDocument.room_id == room.id)
        )
        or 0
    )
    flag_count = int(
        await db.scalar(
            select(func.coalesce(func.sum(DataRoomDocument.findings_count), 0)).where(
                DataRoomDocument.room_id == room.id
            )
        )
        or 0
    )
    critical = int(
        await db.scalar(
            select(func.count(DataRoomDocument.id)).where(
                DataRoomDocument.room_id == room.id,
                DataRoomDocument.red_flags_json.is_not(None),
            )
        )
        or 0
    )
    room.summary_json = {
        "document_count": count,
        "flag_count": flag_count,
        "flagged_document_count": critical,
    }


async def refresh_red_flags(
    db: AsyncSession, actor: ActorContext, room_id: UUID
) -> dict:
    """Re-runs the deterministic pass over every document in the room."""
    room = await _get_room(db, actor, room_id)
    await _ensure_matter(db, actor, room.matter_id)
    documents = list(
        (
            await db.scalars(
                select(DataRoomDocument).where(DataRoomDocument.room_id == room.id)
            )
        ).all()
    )
    for document in documents:
        flags = red_flags_for(document.content_text or "", document.filename)
        document.red_flags_json = flags
        document.findings_count = len(flags)
    await _refresh_room_summary(db, room)
    await db.commit()
    return {
        "room_id": str(room.id),
        "document_count": len(documents),
        "flag_count": room.summary_json.get("flag_count", 0),
    }


# --- Q&A over the room -------------------------------------------------------


def _keyword_answer(question: str, documents: list[DataRoomDocument], limit: int = 5) -> dict:
    terms = [
        term
        for term in re.findall(r"[a-zA-Z\u0900-\u097F]{4,}", question.casefold())
        if term not in {"what", "which", "where", "when", "who", "this", "that", "with", "from", "about", "there", "their", "have", "does", "the", "and", "for", "are"}
    ]
    ranked: list[tuple[float, DataRoomDocument]] = []
    for document in documents:
        lowered = (document.content_text or "").casefold()
        if not lowered:
            continue
        hits = sum(1 for term in terms if term in lowered)
        if hits:
            ranked.append((hits / max(1, len(terms)), document))
    ranked.sort(key=lambda pair: -pair[0])
    sources = []
    for score, document in ranked[:limit]:
        lowered = (document.content_text or "").casefold()
        first_hit = min((lowered.find(term) for term in terms if term in lowered), default=0)
        snippet = (document.content_text or "")[max(0, first_hit - 120): first_hit + 320]
        sources.append(
            {
                "document_id": str(document.id),
                "filename": document.filename,
                "score": round(score, 3),
                "snippet": snippet.strip(),
            }
        )
    return {
        "mode": "deterministic",
        "answer": (
            f"Found {len(sources)} document(s) matching your question. "
            "Read the quoted passages before relying on them — this is a keyword "
            "match, not a legal opinion."
            if sources
            else "No document in the room matches those terms. Add the documents or rephrase."
        ),
        "sources": sources,
    }


async def room_qa(
    db: AsyncSession,
    actor: ActorContext,
    room_id: UUID,
    *,
    question: str,
    allow_remote: bool = False,
    output_language: str = "en",
) -> dict:
    """Q&A over the room's own text. A model (when configured and opted in)
    answers with the room as context; otherwise a keyword answer quotes the
    matching passages with their source documents."""
    room = await _get_room(db, actor, room_id)
    await _ensure_matter(db, actor, room.matter_id)
    documents = list(
        (
            await db.scalars(
                select(DataRoomDocument).where(DataRoomDocument.room_id == room.id)
            )
        ).all()
    )
    ai_status = await ai_service.provider_status()
    ai_on = bool(ai_status.get("local_enabled")) or bool(
        ai_status.get("remote_enabled") and allow_remote
    )
    if not ai_on:
        return _keyword_answer(question, documents)

    corpus = "\n\n".join(
        f"[{i + 1}] {document.filename}\n{document.content_text[:4000]}"
        for i, document in enumerate(documents[:40])
    )
    try:
        ai_run = await ai_service.run_reasoning(
            db,
            AIReasoningRequest(
                matter_id=room.matter_id,
                task_type=AITaskType.DOCUMENT_SUMMARY,
                query=(
                    f"Answer this due-diligence question from the data room only: {question}\n\n"
                    f"Data room: {room.name}\n\nDocuments:\n{corpus}\n\n"
                    "Quote the document and passage each answer rests on. If the room does "
                    "not contain the answer, say so plainly rather than guessing."
                ),
                output_language=output_language,
                allow_remote=allow_remote,
            ),
        )
        return {
            "mode": "ai",
            "answer": ai_run.response_text,
            "ai_run_id": str(ai_run.id),
            "verification_status": str(ai_run.verification_status),
            "sources": [],
        }
    except Exception as exc:  # noqa: BLE001 - fall back to the keyword answer
        result = _keyword_answer(question, documents)
        result["note"] = f"Model run failed ({type(exc).__name__}); used the keyword answer."
        return result
