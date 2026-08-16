"""Seed fixtures for the authenticated security matrix (campaign, synthetic only).

Creates: an org with two lawyer members, a client whose name must never leak,
and a matter behind an ETHICAL_WALL/EXPLICIT profile granted to member A only.
Member B must be denied the matter. Nothing here is client data.

Usage (from apps/api):

    python -m scripts.seed_security_matrix_fixtures "sqlite+aiosqlite:///./matrix.db"

Prints the fixture IDs and member B's credentials for the matrix run.
"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model
from app.models.crm import Client, ClientStatus, ClientType
from app.models.matter import Matter
from app.models.security import (
    AccessEffect,
    ConfidentialityLevel,
    MatterAccessGrant,
    MatterAccessMode,
    MatterSecurityProfile,
    Organization,
    OrganizationMembership,
    OrganizationRole,
    SecurityUser,
)
from app.services.security.crypto import hash_password

PASSWORD = "matrix-local-dev-password-2026"


async def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else "sqlite+aiosqlite:///./matrix.db"
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as db:
        org = Organization(name="Security Matrix Firm", slug="security-matrix-firm")
        db.add(org)
        await db.flush()

        user_a = SecurityUser(
            email="member.a@example.test",
            display_name="Member A",
            password_hash=hash_password(PASSWORD),
        )
        user_b = SecurityUser(
            email="member.b@example.test",
            display_name="Member B",
            password_hash=hash_password(PASSWORD),
        )
        db.add_all([user_a, user_b])
        await db.flush()
        member_a = OrganizationMembership(
            organization_id=org.id, user_id=user_a.id, role=OrganizationRole.LAWYER
        )
        member_b = OrganizationMembership(
            organization_id=org.id, user_id=user_b.id, role=OrganizationRole.LAWYER
        )
        db.add_all([member_a, member_b])
        await db.flush()

        client = Client(
            organization_id=org.id,
            client_number="SMC-0001",
            client_type=ClientType.INDIVIDUAL,
            status=ClientStatus.ACTIVE,
            display_name="Secret Acquisition Client XYZ",
            legal_name="Secret Acquisition Client XYZ",
        )
        db.add(client)
        await db.flush()

        matter = Matter(
            title="Secret Acquisition Matter (wall)",
            jurisdiction="India",
            court_name="Delhi High Court",
            organization_id=org.id,
        )
        db.add(matter)
        await db.flush()

        db.add(
            MatterSecurityProfile(
                matter_id=matter.id,
                classification=ConfidentialityLevel.ETHICAL_WALL,
                access_mode=MatterAccessMode.EXPLICIT,
            )
        )
        db.add(
            MatterAccessGrant(
                matter_id=matter.id,
                membership_id=member_a.id,
                effect=AccessEffect.ALLOW,
            )
        )
        await db.commit()

        print(f"matter_id={matter.id}")
        print(f"client_display_name={client.display_name}")
        print(f"member_a_membership={member_a.id}")
        print(f"member_b_email={user_b.email}")
        print(f"member_b_password={PASSWORD}")
        print(f"org_slug={org.slug}")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
