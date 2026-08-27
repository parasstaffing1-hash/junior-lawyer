"""Proof that an anonymous caller cannot read another firm's work product.

The service layer filters by visible matters only when an actor is present:

    actor = get_current_actor()
    if actor is not None:
        stmt = stmt.where(LegalDraft.matter_id.in_(visible))

Read that with no actor. The filter is skipped, and the query returns every
row in the table. The scoping is therefore only as strong as the route's
authentication — and where a route forgot `require_actor`, there is none.

This test seeds one firm's draft and asks for it with no session at all. It is
the regression test for that defect: it must fail loudly if the boundary is
ever removed again.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.base import Base
from app.models import *  # noqa: F401,F403


@pytest.fixture(scope="module")
def client_with_a_confidential_draft():
    """One firm, one matter, one draft titled so a leak is unmistakable."""
    with TemporaryDirectory() as tmp:
        url = f"sqlite+aiosqlite:///{Path(tmp).as_posix()}/leak.db"

        from app.db import session as session_module

        engine = create_async_engine(url, poolclass=NullPool)

        async def _seed() -> None:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            maker = async_sessionmaker(engine, expire_on_commit=False)
            from app.models.drafting import LegalDraft, LegalDraftStatus
            from app.models.matter import Matter
            from app.models.security import Organization

            async with maker() as db:
                org = Organization(name="Rival Firm LLP", slug="rival-firm")
                db.add(org)
                await db.flush()
                matter = Matter(
                    title="Confidential Merger — Project Nightingale",
                    jurisdiction="India",
                    organization_id=org.id,
                )
                db.add(matter)
                await db.flush()
                db.add(
                    LegalDraft(
                        matter_id=matter.id,
                        title="PRIVILEGED settlement strategy",
                        draft_type="application",
                        status=LegalDraftStatus.DRAFT,
                        language="en",
                    )
                )
                await db.commit()

        asyncio.run(_seed())

        original = session_module.AsyncSessionLocal
        session_module.AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

        from app.main import app

        try:
            yield TestClient(app)
        finally:
            session_module.AsyncSessionLocal = original


def test_anonymous_caller_cannot_list_another_firms_drafts(
    client_with_a_confidential_draft: TestClient,
) -> None:
    client = client_with_a_confidential_draft
    response = client.get("/api/v1/drafting")

    assert response.status_code in {401, 403}, (
        "GET /api/v1/drafting answered an anonymous caller with "
        f"{response.status_code}. Body: {response.text[:400]}"
    )


def test_anonymous_caller_cannot_read_the_procedure_diary(
    client_with_a_confidential_draft: TestClient,
) -> None:
    """Hearings and deadlines name the matter and the court."""
    client = client_with_a_confidential_draft
    for path in ("/api/v1/procedure/hearings", "/api/v1/procedure/deadlines"):
        response = client.get(path)
        assert response.status_code in {401, 403}, (
            f"{path} answered an anonymous caller with {response.status_code}. "
            f"Body: {response.text[:300]}"
        )
