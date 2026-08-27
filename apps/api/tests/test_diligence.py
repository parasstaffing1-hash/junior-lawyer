"""Due-diligence data room: rooms, content-deduped ingestion, the deterministic
red-flag pass, and Q&A over the room's own text.

Red flags are findings a lawyer reviews — every one carries its source snippet,
and identical content is folded, never duplicated.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.diligence import DataRoomDocument, DataRoomStatus
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.diligence import service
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
    organization = Organization(name="Diligence Chambers", slug="diligence-chambers")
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
        title="Target acquisition", jurisdiction="India", organization_id=actor.organization_id
    )
    db.add(matter)
    await db.commit()
    await db.refresh(matter)
    return matter


async def test_room_lifecycle_and_dedupe_ingestion(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)

    room = await service.create_room(db, actor, matter_id=matter.id, name="Acquisition data room")
    assert room.status == DataRoomStatus.OPEN
    assert room.summary_json == {}

    text = "Sale and Purchase Agreement. The buyer shall pay Rs. 5,00,000 upon signing. Aadhaar 2345 6789 0123."
    first = await service.ingest_document(db, actor, room.id, filename="spa.pdf", content=text)
    duplicate = await service.ingest_document(db, actor, room.id, filename="spa-copy.pdf", content=text)
    assert first.id == duplicate.id, "identical content must fold to one row"

    await db.refresh(room)
    assert room.summary_json["document_count"] == 1
    assert room.summary_json["flag_count"] >= 1

    docs = await service.list_documents(db, actor, room.id)
    assert len(docs) == 1
    kinds = {flag["kind"] for flag in docs[0].red_flags_json}
    assert "aadhaar" in kinds, "Aadhaar pattern must be flagged"
    assert "penalty" not in kinds

    rooms = await service.list_rooms(db, actor, matter.id)
    assert [r.id for r in rooms] == [room.id]


async def test_red_flag_checklist_and_refresh(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    room = await service.create_room(db, actor, matter_id=matter.id, name="Room")

    clean = await service.ingest_document(
        db, actor, room.id,
        filename="clean.pdf",
        content="This is a plain background note with no flags at all.",
    )
    assert clean.findings_count == 0

    risky = "Terms to be filled. Liquidated damages of Rs. 1,00,000 or a penalty of Rs. 2,50,000 apply."
    flagged = await service.ingest_document(
        db, actor, room.id, filename="terms.pdf", content=risky
    )
    kinds = {flag["kind"] for flag in flagged.red_flags_json}
    assert "placeholder" in kinds
    assert "penalty" in kinds
    assert "conflicting_amounts" in kinds

    result = await service.refresh_red_flags(db, actor, room.id)
    assert result["document_count"] == 2
    assert result["flag_count"] >= 1


async def test_room_qa_keyword_mode_quotes_sources(db) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    room = await service.create_room(db, actor, matter_id=matter.id, name="Room")
    await service.ingest_document(
        db, actor, room.id,
        filename="employment.pdf",
        content="The employee's monthly salary is Rs. 40,000 and he has worked here since 2019.",
    )
    await service.ingest_document(
        db, actor, room.id,
        filename="unrelated.pdf",
        content="The office kitchen is on the third floor.",
    )

    result = await service.room_qa(db, actor, room.id, question="What is the monthly salary?")
    assert result["mode"] == "deterministic"
    assert result["sources"], "keyword Q&A must quote the matching document"
    assert result["sources"][0]["filename"] == "employment.pdf"
    assert "40,000" in result["sources"][0]["snippet"]

    missing = await service.room_qa(db, actor, room.id, question="What is the pension plan?")
    assert missing["sources"] == []


async def test_room_access_is_enforced(db) -> None:
    actor = await make_actor(db)
    other_org = Organization(name="Other Org", slug="other-org")
    db.add(other_org)
    await db.commit()
    foreign = Matter(title="Foreign", jurisdiction="India", organization_id=other_org.id)
    db.add(foreign)
    await db.commit()
    await db.refresh(foreign)

    with pytest.raises(HTTPException) as exc:
        await service.create_room(db, actor, matter_id=foreign.id, name="Sneak")
    assert exc.value.status_code == 403
