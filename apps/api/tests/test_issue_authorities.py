"""The authority edge: a litigation issue tied to the statutes and judgments
that bear on it.

The point of the edge is the chain the agent walks — issue -> authority ->
proposition. These tests pin the edges that matter: a citation-only link for
authorities not yet ingested, a corpus-backed link that derives its citation
instead of trusting a hand-typed string, and the guard that stops a link from
pointing at two places at once.
"""
from __future__ import annotations

from uuid import uuid4

import pytest

pytest.importorskip("aiosqlite")
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model for metadata
from app.models.evidence import IssueAuthorityLink, IssueAuthorityType, LitigationIssue
from app.models.legal_corpus import LegalSource, LegalSourceKind, Statute, StatuteSection
from app.models.matter import Matter
from app.models.security import (
    Organization,
    OrganizationMembership,
    OrganizationRole,
    SecurityUser,
)
from app.schemas.evidence import IssueAuthorityCreate
from app.services.evidence import service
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
    matter = Matter(title="Test matter", jurisdiction="India", organization_id=actor.organization_id)
    db.add(matter)
    await db.flush()
    return matter


async def make_issue(db: AsyncSession, matter: Matter, code: str = "lim") -> LitigationIssue:
    issue = LitigationIssue(matter_id=matter.id, code=code, title="Limitation")
    db.add(issue)
    await db.flush()
    return issue


async def make_section(db: AsyncSession) -> StatuteSection:
    source = LegalSource(code="ina", name="India Code", kind=LegalSourceKind.INDIA_CODE)
    db.add(source)
    await db.flush()
    statute = Statute(
        source_id=source.id,
        external_id="nlim-act",
        title_en="Limitation Act, 1963",
        short_title="Limitation Act",
    )
    db.add(statute)
    await db.flush()
    section = StatuteSection(
        statute_id=statute.id,
        section_key="s18",
        section_number="18",
        heading_en="Effect of acknowledgment in writing",
    )
    db.add(section)
    await db.flush()
    return section


async def test_a_citation_only_link_round_trips(db: AsyncSession) -> None:
    """An authority the corpus does not know yet can still be recorded."""
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    issue = await make_issue(db, matter)

    created = await service.add_issue_authority(
        db,
        actor,
        issue.id,
        IssueAuthorityCreate(
            authority_type=IssueAuthorityType.OTHER,
            citation="Some ruling relied on in practice",
            proposition="A written acknowledgment starts limitation afresh.",
        ),
    )
    assert created.citation == "Some ruling relied on in practice"
    assert created.created_by_membership_id == actor.membership_id

    rows = await service.list_issue_authorities(db, actor, issue.id)
    assert len(rows) == 1
    assert rows[0].proposition == "A written acknowledgment starts limitation afresh."

    await service.remove_issue_authority(db, actor, created.id)
    assert await service.list_issue_authorities(db, actor, issue.id) == []


async def test_a_statute_section_link_derives_its_citation(db: AsyncSession) -> None:
    """The citation comes from the corpus row, not from whatever was typed."""
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    issue = await make_issue(db, matter)
    section = await make_section(db)

    created = await service.add_issue_authority(
        db,
        actor,
        issue.id,
        IssueAuthorityCreate(
            authority_type=IssueAuthorityType.STATUTE,
            statute_section_id=section.id,
            proposition="An acknowledgment in writing extends limitation.",
        ),
    )
    assert created.statute_section_id == section.id
    assert created.citation == "Limitation Act — s. 18"


async def test_a_link_cannot_point_at_a_statute_and_a_judgment_at_once(db: AsyncSession) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    issue = await make_issue(db, matter)
    section = await make_section(db)

    with pytest.raises(HTTPException) as exc:
        await service.add_issue_authority(
            db,
            actor,
            issue.id,
            IssueAuthorityCreate(
                authority_type=IssueAuthorityType.STATUTE,
                statute_section_id=section.id,
                judgment_id=uuid4(),
                proposition="Ambiguous target.",
            ),
        )
    assert exc.value.status_code == 400


async def test_a_missing_statute_section_is_a_404(db: AsyncSession) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    issue = await make_issue(db, matter)

    with pytest.raises(HTTPException) as exc:
        await service.add_issue_authority(
            db,
            actor,
            issue.id,
            IssueAuthorityCreate(
                authority_type=IssueAuthorityType.STATUTE,
                statute_section_id=uuid4(),
                proposition="Points at nothing.",
            ),
        )
    assert exc.value.status_code == 404


async def test_a_missing_issue_is_a_404(db: AsyncSession) -> None:
    actor = await make_actor(db)
    with pytest.raises(HTTPException) as exc:
        await service.add_issue_authority(
            db,
            actor,
            uuid4(),
            IssueAuthorityCreate(proposition="Nowhere to hang."),
        )
    assert exc.value.status_code == 404


async def test_authorities_appear_in_the_graph_as_governed_by_edges(db: AsyncSession) -> None:
    """The chain the agent walks is visible: issue -> authority."""
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    issue = await make_issue(db, matter)
    await service.add_issue_authority(
        db,
        actor,
        issue.id,
        IssueAuthorityCreate(
            authority_type=IssueAuthorityType.JUDGMENT,
            citation="AIR 1979 SC 1628",
            proposition="Binding on the point.",
        ),
    )

    result = await service.graph(db, actor, matter.id)
    authority_nodes = [n for n in result["nodes"] if n["type"] == "authority"]
    assert len(authority_nodes) == 1
    assert authority_nodes[0]["label"] == "AIR 1979 SC 1628"
    edges = [e for e in result["edges"] if e["type"] == "governed_by"]
    assert len(edges) == 1
    assert edges[0]["source"] == f"issue:{issue.id}"
    assert edges[0]["target"] == authority_nodes[0]["id"]


async def test_authorities_are_scoped_to_their_issue(db: AsyncSession) -> None:
    actor = await make_actor(db)
    matter = await make_matter(db, actor)
    first = await make_issue(db, matter)
    second = await make_issue(db, matter, code="burden")

    await service.add_issue_authority(
        db, actor, first.id, IssueAuthorityCreate(proposition="Belongs to the first issue.")
    )
    rows = await service.list_issue_authorities(db, actor, second.id)
    assert rows == []
    assert len(await service.list_issue_authorities(db, actor, first.id)) == 1
