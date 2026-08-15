"""eDiscovery: ingestion, dedupe, findings, review, and sampling validation.

The pipeline is deterministic bookkeeping: duplicates are clustered, never
deleted; findings are rows a reviewer can overrule; validation estimates come
from a random sample, never the queue order.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.ediscovery import (
    CodingDecisionValue,
    DedupeKind,
    DiscoveryBatchStatus,
    DiscoveryDocument,
    FindingKind,
)
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.ediscovery import service
from app.services.security.context import ActorContext
from app.services.security.crypto import hash_password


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
    organization = Organization(name="Example Chambers", slug="example-chambers")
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
        title="Discovery matter", jurisdiction="India", organization_id=actor.organization_id
    )
    db.add(matter)
    await db.commit()
    await db.refresh(matter)
    return matter


async def test_ingest_dedupes_exactly_and_flags_pii(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    batch = await service.create_batch(db, actor, matter.id, name="Emails round 1")

    text = "Re: delivery contract — please find the invoice. Aadhaar 2345 6789 0123, PAN ABCDE1234F."
    first = await service.ingest_item(
        db, actor, batch.id, filename="email-1.eml", content=text, mime_type="message/rfc822"
    )
    # Exact duplicate — clustered, not deleted.
    duplicate = await service.ingest_item(
        db, actor, batch.id, filename="email-1-copy.eml", content=text, mime_type="message/rfc822"
    )
    # Near duplicate — only whitespace differs.
    near = await service.ingest_item(
        db, actor, batch.id, filename="email-1-renamed.eml",
        content="Re:  delivery contract — please find the invoice.  Aadhaar 2345 6789 0123, PAN ABCDE1234F.",
        mime_type="message/rfc822",
    )
    await service.complete_batch(db, actor, batch.id)

    assert first.id == duplicate.id  # same sha → same row
    assert first.pii_flags_json, "Aadhaar/PAN patterns must be flagged"
    kinds = {f["kind"] for f in first.pii_flags_json}
    assert "aadhaar" in kinds and "pan" in kinds
    assert first.language == "en"

    docs = await service.list_documents(db, actor, matter.id)
    assert len(docs) == 2  # exact dup folded, near dup kept as a row
    assert batch.exact_duplicates == 1
    assert batch.near_duplicates == 1
    assert batch.status == DiscoveryBatchStatus.READY

    from app.models.ediscovery import DiscoveryDedupeCluster

    clusters = list(
        (
            await db.scalars(
                select(DiscoveryDedupeCluster).where(DiscoveryDedupeCluster.batch_id == batch.id)
            )
        ).all()
    )
    assert any(c.dedupe_kind == DedupeKind.EXACT for c in clusters)
    assert any(c.dedupe_kind == DedupeKind.NEAR for c in clusters)


async def test_review_coding_and_validation_sample(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    batch = await service.create_batch(db, actor, matter.id, name="Review set")

    relevant = "This is the supply agreement and delivery schedule with payment terms."
    other = "Internal note about the office lunch menu."
    doc_a = await service.ingest_item(db, actor, batch.id, filename="a.pdf", content=relevant)
    doc_b = await service.ingest_item(db, actor, batch.id, filename="b.pdf", content=other)
    doc_c = await service.ingest_item(
        db, actor, batch.id, filename="c.eml",
        content="PRIVILEGED — legal advice from counsel regarding the dispute.",
        is_email=True,
    )
    await service.complete_batch(db, actor, batch.id)

    # Privilege cue surfaced as a finding, not a verdict.
    findings = list(
        (
            await db.scalars(
                select(DiscoveryFinding).where(DiscoveryFinding.document_id == doc_c.id)
            )
        ).all()
    )
    assert any(f.kind == FindingKind.PRIVILEGE for f in findings)
    assert all(f.confidence < 1.0 for f in findings)

    queue = await service.create_review_queue(
        db, actor, matter.id, name="Round 1", assigned_to="junior@example.com"
    )
    assert queue.total_documents == 3

    await service.code_document(
        db, actor, queue.id, doc_a.id,
        decision=CodingDecisionValue.RELEVANT, rationale="Core agreement",
    )
    await service.code_document(
        db, actor, queue.id, doc_c.id,
        decision=CodingDecisionValue.PRIVILEGED, rationale="From counsel",
    )
    await db.refresh(queue)
    assert queue.coded_count == 2
    assert queue.relevant_count == 1
    assert queue.privileged_count == 1

    # Privilege confirmation becomes a finding with full confidence.
    confirmed = list(
        (
            await db.scalars(
                select(DiscoveryFinding).where(
                    DiscoveryFinding.document_id == doc_c.id,
                    DiscoveryFinding.label == "privilege:confirmed",
                )
            )
        ).all()
    )
    assert len(confirmed) == 1
    assert confirmed[0].confidence == 1.0

    sample = await service.validation_sample(db, actor, matter.id, sample_size=5)
    assert sample["sample_size"] == 3
    assert sample["universe_total"] == 3
    assert sample["coded_in_sample"] == 2
    assert sample["note"]
