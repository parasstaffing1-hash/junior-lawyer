"""End-to-end citator walkthrough over real HTTP.

Every other citator test calls the service layer directly. That leaves the
parts a lawyer actually touches untested: routing, auth, request validation,
response serialisation, and the session cookie. A route can be unmounted, a
response model can fail to serialise, and an endpoint can 401 for the wrong
reason, with the service tests all still green.

This drives the assembled application through `TestClient` against a real
database, authenticating the way a browser does — bootstrap, then login, then
cookies for every later call. Nothing is stubbed and no dependency is
overridden except the database URL.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403

PASSWORD = "citator-e2e-password-1"


@pytest.fixture
def client():
    """The assembled app against a real file-backed SQLite database.

    A file rather than `:memory:` because the app opens its own connections;
    an in-memory database would give each connection a private empty schema.
    """
    with TemporaryDirectory() as tmp:
        url = f"sqlite+aiosqlite:///{Path(tmp).as_posix()}/e2e.db"

        from app.core.config import settings
        from app.db import session as session_module

        # NullPool: the app runs in TestClient's event loop while the seed
        # helpers below run in their own. A pooled aiosqlite connection reused
        # across loops fails in ways that look like data problems.
        engine = create_async_engine(url, poolclass=NullPool)

        async def _create() -> None:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

        asyncio.run(_create())

        maker = async_sessionmaker(engine, expire_on_commit=False)
        original_maker = session_module.AsyncSessionLocal
        original_secret = settings.security_bootstrap_secret
        session_module.AsyncSessionLocal = maker
        settings.security_bootstrap_secret = None

        from app.main import app

        try:
            yield TestClient(app)
        finally:
            session_module.AsyncSessionLocal = original_maker
            settings.security_bootstrap_secret = original_secret


def _sign_in(client: TestClient, slug: str = "citator-e2e") -> None:
    bootstrap = client.post(
        "/api/v1/security/bootstrap",
        json={
            "organization_name": "Citator E2E LLP",
            "organization_slug": slug,
            "admin_email": "owner@citator-e2e.test",
            "admin_name": "Owner Advocate",
            "password": PASSWORD,
        },
    )
    assert bootstrap.status_code == 201, bootstrap.text

    login = client.post(
        "/api/v1/security/auth/login",
        json={"email": "owner@citator-e2e.test", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    # TestClient keeps the session cookie on the client, exactly as a browser
    # would; nothing below passes credentials explicitly.


def test_citator_endpoints_require_authentication(client: TestClient) -> None:
    """Before anything else: these routes must not be open.

    Treatment data names matters and the authorities argued in them. An
    unauthenticated read here would be a disclosure, so this is asserted
    first and separately.
    """
    for method, path in (
        ("GET", "/api/v1/citator/summary"),
        ("GET", "/api/v1/citator/review"),
    ):
        response = client.request(method, path)
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"


def test_full_citator_walkthrough_over_http(client: TestClient) -> None:
    """The whole loop a lawyer performs, through the real stack."""
    _sign_in(client)

    # --- the corpus a real ingest would have produced ----------------------
    from app.models.legal_corpus import (
        CitationResolutionStatus,
        CourtLevel,
        Judgment,
        JudgmentCitation,
        JudgmentParagraph,
        LegalSource,
        LegalSourceKind,
    )
    from app.db import session as session_module

    async def _seed() -> tuple[str, str]:
        async with session_module.AsyncSessionLocal() as db:
            source = LegalSource(
                code="e2e-sc",
                name="Supreme Court of India",
                kind=LegalSourceKind.SUPREME_COURT,
                base_url="https://main.sci.gov.in",
                official=True,
                enabled=True,
            )
            db.add(source)
            await db.flush()

            cited = Judgment(
                source_id=source.id,
                external_id="e2e-cited",
                case_title="Ramesh Kumar v State of Maharashtra",
                neutral_citation="(2015) 4 SCC 1",
                court_name="Supreme Court of India",
                court_level=CourtLevel.SUPREME_COURT,
                full_text="",
                normalized_text="",
            )
            citing = Judgment(
                source_id=source.id,
                external_id="e2e-citing",
                case_title="Constitution Bench v Ramesh Kumar",
                neutral_citation="(2021) 2 SCC 100",
                court_name="Supreme Court of India",
                court_level=CourtLevel.SUPREME_COURT,
                full_text="",
                normalized_text="",
            )
            db.add_all([cited, citing])
            await db.flush()

            text = (
                "Having considered the submissions, we are of the view that "
                "Ramesh Kumar v. State of Maharashtra is hereby overruled."
            )
            paragraph = JudgmentParagraph(
                judgment_id=citing.id,
                paragraph_number="42",
                position=1,
                text=text,
                normalized_text=text.casefold(),
            )
            db.add(paragraph)
            await db.flush()
            db.add(
                JudgmentCitation(
                    citing_judgment_id=citing.id,
                    paragraph_id=paragraph.id,
                    cited_judgment_id=cited.id,
                    raw_citation="Ramesh Kumar v. State of Maharashtra",
                    normalized_citation="ramesh kumar v. state of maharashtra",
                    status=CitationResolutionStatus.RESOLVED,
                )
            )
            await db.commit()
            return str(cited.id), str(citing.id)

    cited_id, citing_id = asyncio.run(_seed())

    # --- an uncited authority is unknown, never "good" ---------------------
    health = client.get(f"/api/v1/citator/judgments/{cited_id}/health")
    assert health.status_code == 200, health.text
    assert health.json()["health"] == "unknown"

    # --- extraction reads the treatment out of the citing judgment ---------
    extract = client.post(f"/api/v1/citator/judgments/{citing_id}/extract")
    assert extract.status_code == 200, extract.text
    assert extract.json()["treatments_created"] == 1

    health = client.get(f"/api/v1/citator/judgments/{cited_id}/health").json()
    assert health["health"] == "overruled"
    assert health["overruled_count"] == 1
    assert health["verified_count"] == 0
    assert health["unverified_count"] == 1

    # --- the evidence is quoted, with its paragraph -------------------------
    treatments = client.get(f"/api/v1/citator/judgments/{cited_id}/treatments")
    assert treatments.status_code == 200, treatments.text
    row = treatments.json()[0]
    assert row["treatment"] == "overruled"
    assert row["paragraph_number"] == "42"
    assert "hereby overruled" in row["evidence_quote"]
    assert row["verified"] is False

    # --- the review queue surfaces it, most consequential first ------------
    queue = client.get("/api/v1/citator/review")
    assert queue.status_code == 200, queue.text
    assert queue.json()[0]["treatment_id"] == row["treatment_id"]

    # --- a lawyer confirms it, and that is recorded as their reading -------
    decision = client.patch(
        f"/api/v1/citator/treatments/{row['treatment_id']}/review",
        json={"accepted": True},
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["verified"] is True

    confirmed = client.get(f"/api/v1/citator/judgments/{cited_id}/health").json()
    assert confirmed["verified_count"] == 1
    assert confirmed["unverified_count"] == 0

    # A confirmed treatment leaves the queue.
    assert client.get("/api/v1/citator/review").json() == []

    summary = client.get("/api/v1/citator/summary").json()
    assert summary["treatments"] == 1
    assert summary["verified"] == 1
    assert summary["awaiting_review"] == 0


def test_rejected_treatment_is_not_rederived_over_http(client: TestClient) -> None:
    """A lawyer's rejection must survive re-extraction.

    This is the property that makes the review queue worth using: correcting
    the same machine error twice would teach a firm to ignore it.
    """
    _sign_in(client, slug="citator-e2e-reject")

    from app.models.legal_corpus import (
        CitationResolutionStatus,
        CourtLevel,
        Judgment,
        JudgmentCitation,
        JudgmentParagraph,
        LegalSource,
        LegalSourceKind,
    )
    from app.db import session as session_module

    async def _seed() -> tuple[str, str]:
        async with session_module.AsyncSessionLocal() as db:
            source = LegalSource(
                code="e2e-hc",
                name="High Court",
                kind=LegalSourceKind.HIGH_COURT,
                base_url="https://example.invalid",
                official=True,
                enabled=True,
            )
            db.add(source)
            await db.flush()
            cited = Judgment(
                source_id=source.id, external_id="c1", case_title="Alpha v Beta",
                court_name="High Court", court_level=CourtLevel.HIGH_COURT,
                full_text="", normalized_text="",
            )
            citing = Judgment(
                source_id=source.id, external_id="c2", case_title="Gamma v Alpha",
                court_name="High Court", court_level=CourtLevel.HIGH_COURT,
                full_text="", normalized_text="",
            )
            db.add_all([cited, citing])
            await db.flush()
            text = "We are unable to agree with Alpha v. Beta and decline to follow it."
            paragraph = JudgmentParagraph(
                judgment_id=citing.id, paragraph_number="7", position=1,
                text=text, normalized_text=text.casefold(),
            )
            db.add(paragraph)
            await db.flush()
            db.add(
                JudgmentCitation(
                    citing_judgment_id=citing.id, paragraph_id=paragraph.id,
                    cited_judgment_id=cited.id, raw_citation="Alpha v. Beta",
                    normalized_citation="alpha v. beta",
                    status=CitationResolutionStatus.RESOLVED,
                )
            )
            await db.commit()
            return str(cited.id), str(citing.id)

    cited_id, citing_id = asyncio.run(_seed())

    client.post(f"/api/v1/citator/judgments/{citing_id}/extract")
    treatment_id = client.get(f"/api/v1/citator/judgments/{cited_id}/treatments").json()[0][
        "treatment_id"
    ]

    rejected = client.patch(
        f"/api/v1/citator/treatments/{treatment_id}/review",
        json={"accepted": False, "note": "Obiter, not a refusal to follow."},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["rejected"] is True

    # Re-run extraction: the rejection must hold.
    client.post(f"/api/v1/citator/judgments/{citing_id}/extract")

    visible = client.get(f"/api/v1/citator/judgments/{cited_id}/treatments").json()
    assert visible == [], "a rejected treatment came back after re-extraction"

    health = client.get(f"/api/v1/citator/judgments/{cited_id}/health").json()
    assert health["health"] == "unknown"
    assert client.get("/api/v1/citator/review").json() == []
