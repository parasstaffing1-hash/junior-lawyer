"""The Judicex workflow-pack pattern: packs carry match terms, and the matter
layer scores them against the recorded facts and title so the right pack
surfaces without the lawyer remembering its code.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model for metadata
from app.models.intelligence import FactStatus, FactType, MatterFact
from app.models.matter import Matter
from app.services.procedure import service


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def test_suggesting_needs_an_existing_matter(db: AsyncSession) -> None:
    from fastapi import HTTPException
    from uuid import uuid4

    with pytest.raises(HTTPException) as exc:
        await service.suggest_packs(db, uuid4())
    assert exc.value.status_code == 404


async def test_a_cheque_matter_surfaces_the_section_138_pack(db: AsyncSession) -> None:
    await service.seed_builtin_packs(db)
    matter = Matter(title="Cheque dishonour — Acme Traders", jurisdiction="India")
    db.add(matter)
    await db.flush()
    db.add(
        MatterFact(
            matter_id=matter.id,
            fact_key="cheque-1",
            category="financial",
            label="Cheque presented and dishonoured",
            value_text="Return memo issued by the bank",
            normalized_value="return memo",
            fact_type=FactType.MONEY,
            status=FactStatus.CONFIRMED,
        )
    )
    await db.commit()

    suggestions = await service.suggest_packs(db, matter.id)
    assert suggestions, "a cheque matter must surface a pack"
    assert suggestions[0]["code"] == "section_138_ni_act_complaint"
    assert suggestions[0]["score"] >= 3
    assert "cheque" in suggestions[0]["matched_terms"]


async def test_packs_without_matches_are_omitted(db: AsyncSession) -> None:
    await service.seed_builtin_packs(db)
    matter = Matter(title="Matter with no recorded facts", jurisdiction="India")
    db.add(matter)
    await db.commit()

    assert await service.suggest_packs(db, matter.id) == []
