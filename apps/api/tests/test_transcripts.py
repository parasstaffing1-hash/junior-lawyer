"""Transcript intelligence: parsing, ingestion, summarization, designations.

Deterministic-first: with AI off, summarization produces a keyword outline and
the transcript is never left silent. A designation is a row a lawyer owns,
validated against the transcript's own segments.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.models.transcripts import DesignationStatus, TranscriptStatus
from app.services.evidence import transcripts as service
from app.services.security.context import ActorContext
from app.services.security.crypto import hash_password

SRT = """1
00:00:01,000 --> 00:00:04,000
JUDGE: State your name for the record.

2
00:00:05,000 --> 00:00:09,500
WITNESS: My name is Ramesh Kumar. I was driving the truck on the night of the accident.

3
00:00:10,000 --> 00:00:13,000
COUNSEL: How fast were you travelling at the time?
"""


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
    organization = Organization(name="Transcript Chambers", slug="transcript-chambers")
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


async def make_matter(db: AsyncSession, actor: ActorContext) -> Matter:
    matter = Matter(
        title="MACT claim matter", jurisdiction="India", organization_id=actor.organization_id
    )
    db.add(matter)
    await db.commit()
    await db.refresh(matter)
    return matter


def test_parse_srt_extracts_timings_and_speakers() -> None:
    segments = service.parse_srt(SRT)
    assert len(segments) == 3
    assert segments[0]["start_ms"] == 1000
    assert segments[0]["end_ms"] == 4000
    assert segments[0]["speaker"] == "JUDGE"
    assert segments[1]["speaker"] == "WITNESS"
    assert "accident" in segments[1]["text"]


def test_parse_vtt_handles_header_and_dot_separator() -> None:
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nSpeaker 1: Hello.\n"
    segments = service.parse_vtt(vtt)
    assert len(segments) == 1
    assert segments[0]["start_ms"] == 1000
    assert segments[0]["speaker"] == "Speaker 1"


def test_parse_srt_skips_malformed_blocks() -> None:
    text = SRT + "\n\nthis block has no timing\n"
    assert len(service.parse_srt(text)) == 3


async def test_create_and_list_transcript(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    row = await service.create_transcript(
        db,
        actor,
        matter_id=matter.id,
        title="Witness deposition — 12 Aug",
        transcript_text=SRT,
        format="srt",
    )
    assert row.status == TranscriptStatus.PROCESSED
    assert row.speaker_count == 3
    assert len(row.segments) == 3

    listed = await service.list_transcripts(db, actor, matter.id)
    assert [t.id for t in listed] == [row.id]


async def test_summarize_without_provider_is_deterministic(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    row = await service.create_transcript(
        db, actor, matter_id=matter.id, title="Deposition", transcript_text=SRT, format="srt"
    )

    updated = await service.summarize(db, actor, row.id)
    assert updated.status == TranscriptStatus.PROCESSED
    assert updated.summary_json["mode"] == "deterministic"
    assert "3 segments" in updated.summary_json["summary"]
    assert updated.summary_json["issues"], "accident/negligence keywords must match"
    labels = {item["label"] for item in updated.summary_json["issues"]}
    assert "Accident" in labels


async def test_designate_requires_valid_segment_ids(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    row = await service.create_transcript(
        db, actor, matter_id=matter.id, title="Deposition", transcript_text=SRT, format="srt"
    )

    valid_id = row.segments[1].id
    designation = await service.designate(
        db,
        actor,
        row.id,
        label="Witness admits driving",
        reason="Key admission for negligence",
        segment_ids=[valid_id],
    )
    assert designation.status == DesignationStatus.DRAFT
    assert str(valid_id) in designation.segment_ids_json

    with pytest.raises(HTTPException) as exc:
        await service.designate(
            db,
            actor,
            row.id,
            label="Bad",
            reason=None,
            segment_ids=[valid_id, __import__("uuid").uuid4()],
        )
    assert exc.value.status_code == 400

    designations = await service.list_designations(db, actor, row.id)
    assert len(designations) == 1


async def test_witness_outline_reads_passages_and_persists(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    from app.models.evidence import EvidenceWitness, WitnessPrepQuestion

    witness = EvidenceWitness(
        matter_id=matter.id, name="Ramesh Kumar", normalized_name="ramesh kumar",
        kind="fact", source="manual",
    )
    db.add(witness)
    await db.commit()
    await db.refresh(witness)

    row = await service.create_transcript(
        db, actor, matter_id=matter.id, title="Deposition", transcript_text=SRT, format="srt"
    )

    outline = await service.build_witness_outline(
        db, actor, row.id, witness_id=witness.id, persist_questions=False
    )
    assert outline["witness_name"] == "Ramesh Kumar"
    assert outline["passages_found"] >= 1
    assert outline["topic_count"] >= 1
    assert outline["questions_persisted"] == 0
    topics = {item["topic"] for item in outline["outline"]}
    assert any("accident" in topic.casefold() or "speed" in topic.casefold() for topic in topics)

    persisted = await service.build_witness_outline(
        db, actor, row.id, witness_id=witness.id, persist_questions=True
    )
    assert persisted["questions_persisted"] > 0
    questions = (
        await db.scalars(
            select(WitnessPrepQuestion).where(WitnessPrepQuestion.witness_id == witness.id)
        )
    ).all()
    assert len(questions) == persisted["questions_persisted"]
    assert all(q.source == "transcript-outline" for q in questions)


async def test_access_is_enforced(db) -> None:
    actor = await make_actor(db)
    other_org = Organization(name="Other Chambers", slug="other-chambers")
    db.add(other_org)
    await db.commit()
    foreign = Matter(title="Foreign matter", jurisdiction="India", organization_id=other_org.id)
    db.add(foreign)
    await db.commit()
    await db.refresh(foreign)

    with pytest.raises(HTTPException) as exc:
        await service.create_transcript(
            db, actor, matter_id=foreign.id, title="Sneak", transcript_text="hi", format="plain"
        )
    assert exc.value.status_code == 403
