"""Transcript intelligence.

A transcript is text plus its timed segments. The heavy lift the roadmap
defers is audio transcription itself — this service ingests transcripts that
already exist (typed, or produced by the ASR worker behind the jobs queue) and
adds the legal layer: summaries, issue mapping, and designations tied to exact
segments.

Deterministic-first like the rest of the product. With no provider configured,
summarization produces a keyword-grounded outline instead of a model summary —
the same skip-not-fail rule the agent executor uses. A designation is a row a
lawyer owns; nothing here files anything.
"""
from __future__ import annotations

import re
from collections import Counter
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai import AITaskType
from app.models.security import MatterAccessLevel
from app.models.transcripts import (
    DesignationStatus,
    Transcript,
    TranscriptDesignation,
    TranscriptSegment,
    TranscriptStatus,
)
from app.schemas.ai import AIReasoningRequest
from app.services.ai import service as ai_service
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access


# --- parsing -----------------------------------------------------------------
#
# SRT and VTT are the two formats court reporters and ASR tools actually emit.
# The parsers are deliberately tolerant: they skip malformed blocks rather than
# failing the whole file, because a transcript with one bad block is still a
# transcript worth having.


def _to_ms(h: str, m: str, s: str, ms: str) -> int:
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + int(ms.ljust(3, "0"))


_TIMING_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)

_SPEAKER_RE = re.compile(r"^(?:speaker\s*\d+|judge|court|counsel|witness)\s*:\s*", re.IGNORECASE)


def _speaker_and_text(content: str) -> tuple[str | None, str]:
    """Splits 'SPEAKER: text' only when the label is clearly a speaker label —
    all-caps, or a standard role label. A sentence containing a colon keeps its
    integrity."""
    candidate = content.split(":", 1)
    if len(candidate) == 2:
        label = candidate[0].strip()
        rest = candidate[1].strip()
        if label and rest:
            upper = "".join(ch for ch in label if ch.isalpha())
            if (upper.isupper() and len(upper) >= 2) or _SPEAKER_RE.match(content):
                return label, rest
    return None, content


def parse_srt(text: str) -> list[dict]:
    segments: list[dict] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if lines[0].isdigit():
            lines = lines[1:]
            if not lines:
                continue
        match = _TIMING_RE.search(lines[0])
        if not match:
            continue
        content = " ".join(lines[1:]).strip()
        if not content:
            continue
        speaker, body = _speaker_and_text(content)
        segments.append(
            {
                "ordinal": len(segments),
                "start_ms": _to_ms(*match.group(1, 2, 3, 4)),
                "end_ms": _to_ms(*match.group(5, 6, 7, 8)),
                "speaker": speaker,
                "text": body,
            }
        )
    return segments


def parse_vtt(text: str) -> list[dict]:
    # VTT is SRT with a WEBVTT header, optional cue identifiers, and a dot
    # millisecond separator — the same timing regex covers it.
    body = re.sub(r"^WEBVTT.*?\n(?=\d)", "", text, flags=re.DOTALL)
    return parse_srt(body)


def parse_transcript(text: str, format: str) -> list[dict]:
    fmt = (format or "plain").casefold()
    if fmt == "srt":
        return parse_srt(text)
    if fmt == "vtt":
        return parse_vtt(text)
    # Plain text: no timings, one segment per non-empty paragraph.
    return [
        {
            "ordinal": i,
            "start_ms": None,
            "end_ms": None,
            "speaker": None,
            "text": block.strip(),
        }
        for i, block in enumerate(re.split(r"\n\s*\n", text.strip()))
        if block.strip()
    ]


# --- persistence -------------------------------------------------------------


async def _ensure_matter(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> None:
    decision = await decide_matter_access(db, actor, matter_id, required=MatterAccessLevel.WORK)
    if not decision.allowed:
        raise HTTPException(status_code=403, detail=decision.reason)


async def _get(db: AsyncSession, transcript_id: UUID) -> Transcript:
    row = await db.get(Transcript, transcript_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Transcript not found")
    return row


async def create_transcript(
    db: AsyncSession,
    actor: ActorContext,
    *,
    matter_id: UUID,
    title: str,
    transcript_text: str,
    language: str = "en",
    format: str | None = None,
    segments: list[dict] | None = None,
    duration_seconds: int | None = None,
    source_document_id: UUID | None = None,
) -> Transcript:
    await _ensure_matter(db, actor, matter_id)
    if segments is None:
        segments = parse_transcript(transcript_text, format or "plain")
    speakers = {s.get("speaker") for s in segments if s.get("speaker")}
    row = Transcript(
        organization_id=actor.organization_id,
        matter_id=matter_id,
        title=title,
        language=language,
        duration_seconds=duration_seconds,
        source_document_id=source_document_id,
        status=TranscriptStatus.PROCESSED if segments else TranscriptStatus.PENDING,
        transcript_text=transcript_text,
        speaker_count=len(speakers),
        metadata_json={"segment_count": len(segments), "format": format or "plain"},
    )
    db.add(row)
    await db.flush()
    for seg in segments:
        db.add(
            TranscriptSegment(
                transcript_id=row.id,
                ordinal=int(seg["ordinal"]),
                start_ms=seg.get("start_ms"),
                end_ms=seg.get("end_ms"),
                speaker=seg.get("speaker"),
                text=seg["text"],
            )
        )
    await db.commit()
    await db.refresh(row)
    return row


async def list_transcripts(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> list[Transcript]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(Transcript)
                .where(Transcript.matter_id == matter_id)
                .order_by(Transcript.created_at.desc())
            )
        ).all()
    )


async def get_transcript(db: AsyncSession, actor: ActorContext, transcript_id: UUID) -> Transcript:
    row = await _get(db, transcript_id)
    await _ensure_matter(db, actor, row.matter_id)
    return row


# --- summarization -----------------------------------------------------------


_ISSUE_KEYWORDS: list[tuple[str, str]] = [
    ("limitation", "Limitation"),
    ("jurisdiction", "Jurisdiction"),
    ("maintainab", "Maintainability"),
    ("contributory negligence", "Contributory negligence"),
    ("negligence", "Negligence"),
    ("admissibility", "Admissibility"),
    ("evidence", "Evidence"),
    ("quantum", "Quantum / damages"),
    ("liability", "Liability"),
    ("breach", "Breach of contract"),
    ("fraud", "Fraud"),
    ("medical", "Medical evidence"),
    ("injury", "Injury"),
    ("accident", "Accident"),
    ("affidavit", "Affidavit"),
    ("cross-examination", "Cross-examination"),
    ("examination-in-chief", "Examination-in-chief"),
]


def _keyword_outline(text: str) -> list[tuple[str, int]]:
    lowered = text.casefold()
    counts = Counter()
    for needle, label in _ISSUE_KEYWORDS:
        if needle in lowered:
            counts[label] = lowered.count(needle)
    return counts.most_common()


def _compose_outline(transcript: Transcript, issues: list[tuple[str, int]]) -> str:
    lines = [
        f"{len(transcript.segments)} segments, {transcript.speaker_count} speaker"
        f"{'s' if transcript.speaker_count != 1 else ''}."
    ]
    if issues:
        lines.append(
            "Issues the transcript touches (by mention count): "
            + ", ".join(f"{label} ({n})" for label, n in issues)
        )
    else:
        lines.append("No issue keywords matched; the content may be procedural.")
    speakers = sorted({s.speaker for s in transcript.segments if s.speaker})
    if speakers:
        lines.append("Speakers: " + ", ".join(speakers[:12]))
    longest = max(transcript.segments, key=lambda s: len(s.text), default=None)
    if longest and len(longest.text) > 60:
        lines.append("Longest passage: " + longest.text[:200])
    lines.append(
        "No AI provider was configured, so this outline was built from keyword "
        "counts over the transcript rather than written by a model."
    )
    return "\n".join(lines)


async def summarize(
    db: AsyncSession,
    actor: ActorContext,
    transcript_id: UUID,
    *,
    allow_remote: bool = False,
    output_language: str = "en",
) -> Transcript:
    """Produces a summary and stores it on the transcript row.

    With a provider configured (and opted in) the model writes the summary and
    the row points at the AIRun that produced it — verification lives there.
    Otherwise a deterministic keyword outline is composed; the transcript is
    never left silent either way.
    """
    row = await get_transcript(db, actor, transcript_id)
    ai_status = await ai_service.provider_status()
    ai_on = bool(ai_status.get("local_enabled")) or bool(
        ai_status.get("remote_enabled") and allow_remote
    )
    segment_text = "\n".join(
        f"[{s.speaker or 'speaker'}] {s.text}" for s in row.segments
    ) or row.transcript_text

    if ai_on:
        try:
            ai_run = await ai_service.run_reasoning(
                db,
                AIReasoningRequest(
                    matter_id=row.matter_id,
                    task_type=AITaskType.DOCUMENT_SUMMARY,
                    query=(
                        "Summarize this deposition/hearing transcript for the matter file: "
                        "what was said, what was admitted, what was denied, and which "
                        "passages a lawyer would want to cite. Quote key lines exactly.\n\n"
                        f"Transcript: {row.title}\n\n{segment_text[:40000]}"
                    ),
                    output_language=output_language,
                    allow_remote=allow_remote,
                ),
            )
            row.summary_json = {
                "mode": "ai",
                "summary": ai_run.response_text,
                "ai_run_id": str(ai_run.id),
                "verification_status": str(ai_run.verification_status),
            }
            row.status = TranscriptStatus.PROCESSED
        except Exception as exc:  # noqa: BLE001 - fall back to the outline, record why
            issues = _keyword_outline(segment_text)
            row.summary_json = {
                "mode": "deterministic",
                "summary": _compose_outline(row, issues),
                "issues": [{"label": label, "mentions": n} for label, n in issues],
                "note": f"Model run failed ({type(exc).__name__}); used the keyword outline.",
            }
            row.status = TranscriptStatus.PROCESSED
    else:
        issues = _keyword_outline(segment_text)
        row.summary_json = {
            "mode": "deterministic",
            "summary": _compose_outline(row, issues),
            "issues": [{"label": label, "mentions": n} for label, n in issues],
        }
        row.status = TranscriptStatus.PROCESSED
    await db.commit()
    await db.refresh(row)
    return row


# --- designations ------------------------------------------------------------


async def designate(
    db: AsyncSession,
    actor: ActorContext,
    transcript_id: UUID,
    *,
    label: str,
    reason: str | None,
    segment_ids: list[UUID],
    status: DesignationStatus = DesignationStatus.DRAFT,
) -> TranscriptDesignation:
    row = await get_transcript(db, actor, transcript_id)
    existing = {s.id for s in row.segments}
    unknown = [str(sid) for sid in segment_ids if sid not in existing]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Segment ids do not belong to this transcript: {unknown[:3]}",
        )
    designation = TranscriptDesignation(
        transcript_id=row.id,
        matter_id=row.matter_id,
        label=label,
        reason=reason,
        status=status,
        segment_ids_json=[str(sid) for sid in segment_ids],
        created_by_user_id=actor.user_id,
    )
    db.add(designation)
    await db.commit()
    await db.refresh(designation)
    return designation


async def list_designations(
    db: AsyncSession, actor: ActorContext, transcript_id: UUID
) -> list[TranscriptDesignation]:
    row = await get_transcript(db, actor, transcript_id)
    return list(
        (
            await db.scalars(
                select(TranscriptDesignation)
                .where(TranscriptDesignation.transcript_id == row.id)
                .order_by(TranscriptDesignation.created_at.desc())
            )
        ).all()
    )


# --- witness outlines --------------------------------------------------------
#
# A transcript is the best raw material witness prep has: what the witness
# actually said, in their own words, on the record. This composes with the
# existing examination planner — same deterministic philosophy, same section 138
# phases — by reading a witness's passages out of a transcript and generating
# the questions the file needs to ask about each topic.


_OUTLINE_TOPICS: list[tuple[str, str, str]] = [
    ("accident", "The accident / incident", "chief"),
    ("speed", "Speed and manner of driving", "chief"),
    ("injur", "Injury and medical treatment", "chief"),
    ("treatment", "Medical treatment and bills", "chief"),
    ("insurance", "Insurance and policy", "chief"),
    ("employment", "Employment and income", "chief"),
    ("income", "Income and earnings", "chief"),
    ("admits", "Admissions", "cross"),
    ("admitted", "Admissions", "cross"),
    ("denied", "Denials", "cross"),
    ("deny", "Denials", "cross"),
    ("don't remember", "Failures of memory", "cross"),
    ("not remember", "Failures of memory", "cross"),
    ("signature", "Signatures and documents", "cross"),
    ("document", "Documents and records", "cross"),
]


async def build_witness_outline(
    db: AsyncSession,
    actor: ActorContext,
    transcript_id: UUID,
    *,
    witness_id: UUID,
    persist_questions: bool = False,
) -> dict:
    """Reads the witness's passages out of a transcript and builds the topics
    to examine on, with questions per topic in the statutory phases.

    Deterministic: topics come from keyword clusters over the witness's own
    words, and every question quotes the passage it is aimed at. When
    ``persist_questions`` is set, the outline questions are saved as
    WitnessPrepQuestion rows so the witness drawer carries them.
    """
    from app.models.evidence import EvidenceWitness, WitnessPrepQuestion, WitnessPrepStatus

    transcript = await get_transcript(db, actor, transcript_id)
    witness = await db.get(EvidenceWitness, witness_id)
    if witness is None:
        raise HTTPException(status_code=404, detail="Witness not found")
    if witness.matter_id != transcript.matter_id:
        raise HTTPException(status_code=400, detail="Witness and transcript belong to different matters")
    await _ensure_matter(db, actor, transcript.matter_id)

    name_terms = [
        part.casefold() for part in witness.name.replace(",", " ").split() if len(part) > 2
    ]
    passages = [
        segment
        for segment in transcript.segments
        if not name_terms
        or (segment.speaker and any(term in segment.speaker.casefold() for term in name_terms))
        or any(term in segment.text.casefold() for term in name_terms)
    ]

    # Cluster the witness's own passages by topic keyword.
    clusters: dict[str, list[TranscriptSegment]] = {}
    for passage in passages:
        lowered = passage.text.casefold()
        for needle, label, _phase in _OUTLINE_TOPICS:
            if needle in lowered:
                clusters.setdefault(label, []).append(passage)
                break

    outline: list[dict] = []
    persisted: list[dict] = []
    for label, cluster in sorted(clusters.items(), key=lambda pair: -len(pair[1])):
        quotes = [
            {
                "segment_id": str(segment.id),
                "start_ms": segment.start_ms,
                "end_ms": segment.end_ms,
                "speaker": segment.speaker,
                "text": segment.text[:600],
            }
            for segment in cluster[:5]
        ]
        first_quote = cluster[0].text[:300]
        topic = {
            "topic": label,
            "passage_count": len(cluster),
            "quotes": quotes,
            "questions": [
                {
                    "phase": "examination-in-chief",
                    "question": f"Tell us about {label.casefold()} in your own words.",
                    "purpose": f"Let the witness establish the file's account of {label.casefold()} from the transcript passage: \"{first_quote}\".",
                },
                {
                    "phase": "cross",
                    "question": f"You said on the record: \"{first_quote}\" — is that accurate, and is there anything you wish to explain?",
                    "purpose": f"Pin the witness to their own transcript words on {label.casefold()}; be ready with the transcript timestamp.",
                },
            ],
        }
        outline.append(topic)
        if persist_questions:
            for question in topic["questions"]:
                row = WitnessPrepQuestion(
                    matter_id=transcript.matter_id,
                    witness_id=witness.id,
                    question=question["question"],
                    purpose=question["purpose"],
                    question_type=question["phase"],
                    status=WitnessPrepStatus.DRAFT,
                    source="transcript-outline",
                    metadata_json={
                        "transcript_id": str(transcript.id),
                        "topic": label,
                        "segment_id": quotes[0]["segment_id"] if quotes else None,
                    },
                )
                db.add(row)
                persisted.append(row)

    if persist_questions:
        await db.commit()
    return {
        "witness_id": str(witness.id),
        "witness_name": witness.name,
        "transcript_id": str(transcript.id),
        "transcript_title": transcript.title,
        "passages_found": len(passages),
        "topic_count": len(outline),
        "questions_persisted": len(persisted),
        "outline": outline,
        "note": (
            "Deterministic outline from the witness's own transcript passages. "
            "Adapt every question to the live evidence."
        ),
    }
