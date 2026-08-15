"""The Junior Lawyer Bench: LegalBench and Harvey BigLaw Bench task families
adapted to Indian law and runnable against the deterministic evaluators we
already have. The seed is idempotent and the cases must actually run.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model for metadata
from app.models.qa import EvaluationCase, EvaluationCaseStatus, EvaluationSuite
from app.models.security import (
    Organization,
    OrganizationMembership,
    OrganizationRole,
    SecurityUser,
)
from app.services.qa import service as qa_service
from app.services.qa.evaluators import evaluate_probe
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
        organization_id=organization.id, user_id=user.id, role=OrganizationRole.PARTNER
    )
    db.add(membership)
    await db.commit()
    return ActorContext(
        user_id=user.id,
        membership_id=membership.id,
        organization_id=organization.id,
        email=user.email,
        display_name=user.display_name,
        role=OrganizationRole.PARTNER,
        mfa_enrolled=False,
    )


async def test_benchmark_suite_seeds_idempotently(db: AsyncSession) -> None:
    actor = await make_actor(db)
    suite = await qa_service.seed_benchmark_suite(db, actor)
    again = await qa_service.seed_benchmark_suite(db, actor)
    assert again.id == suite.id  # idempotent: the same suite, not a duplicate

    count = await db.scalar(
        select(func.count(EvaluationCase.id)).where(EvaluationCase.suite_id == suite.id)
    )
    assert count == len(qa_service.BENCHMARK_CASES)
    assert suite.suite_key == "junior-lawyer-bench"
    assert "legalbench" in suite.tags_json
    assert "native-india" in suite.tags_json

    native = [case for case in qa_service.BENCHMARK_CASES if case["case_key"].startswith("bench.native.")]
    assert native, "the native-Indian BNS/BNSS/BSA slice must be bundled"
    assert any(case["case_key"].startswith("bench.native.bns.grounding.") for case in native)
    assert any(case["case_key"].startswith("bench.native.bsa.reference.") for case in native)
    assert all(case["evaluator"] in {"statute_grounding", "language_normalization"} for case in native)


def test_statute_grounding_evaluator_pass_and_fail() -> None:
    from app.services.qa.evaluators import evaluate_probe

    good = evaluate_probe(
        "statute_grounding",
        {"answer": "Murder is punishable under the new code. [Source: Section 103, BNS 2023]"},
        {"section_number": "103", "act": "BNS 2023"},
    )
    assert good.passed

    wrong_section = evaluate_probe(
        "statute_grounding",
        {"answer": "The provision is explained. [Source: Section 104, BNS 2023]"},
        {"section_number": "103", "act": "BNS 2023"},
    )
    assert not wrong_section.passed
    assert wrong_section.actual["cited_section"] == "104"

    no_citation = evaluate_probe(
        "statute_grounding",
        {"answer": "The provision is explained without a source tag."},
        {"section_number": "103", "act": "BNS 2023"},
    )
    assert not no_citation.passed

    subsection = evaluate_probe(
        "statute_grounding",
        {"answer": "Details follow. [Source: Section 2(1), BNSS 2023]"},
        {"section_number": "2(1)", "act": "BNSS 2023"},
    )
    assert subsection.passed


async def test_every_benchmark_case_runs_and_passes_today(db: AsyncSession) -> None:
    """A benchmark is only worth seeding if it runs; every case must pass the
    current deterministic engines, or the bench lies about the product."""
    actor = await make_actor(db)
    suite = await qa_service.seed_benchmark_suite(db, actor)
    cases = list(
        (await db.scalars(
            select(EvaluationCase).where(
                EvaluationCase.suite_id == suite.id,
                EvaluationCase.status == EvaluationCaseStatus.ACTIVE,
            )
        )).all()
    )
    assert cases
    failed: list[str] = []
    for case in cases:
        outcome = evaluate_probe(case.evaluator, dict(case.input_json or {}), dict(case.expected_json or {}))
        if not outcome.passed:
            failed.append(f"{case.case_key}: {outcome.details}")
    assert not failed, "benchmark cases must pass against current engines:\n" + "\n".join(failed)
