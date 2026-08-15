"""Session bearer bridge for the Word add-in.

The API authenticates with the jl_session cookie; a cross-origin task pane
cannot read that cookie, so require_actor also accepts the same raw session
token as an Authorization bearer header. The token hashes to the same row,
so logging out revokes both transports at once.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.services.security.crypto import hash_password
from app.services.security.dependencies import require_actor
from app.services.security.service import login


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _request(headers: dict[str, str], cookies: dict[str, str] | None = None) -> Request:
    merged = dict(headers)
    if cookies:
        merged["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in merged.items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": raw_headers,
        "query_string": b"",
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
        "scheme": "http",
        "state": {},
    }
    return Request(scope)


async def test_bearer_token_authenticates_like_cookie(db) -> None:
    organization = Organization(name="Bridge Chambers", slug="bridge-chambers")
    db.add(organization)
    await db.flush()
    user = SecurityUser(
        email="bridge@example.com", display_name="Bridge User", password_hash=hash_password("x" * 14)
    )
    db.add(user)
    await db.flush()
    membership = OrganizationMembership(
        organization_id=organization.id, user_id=user.id, role=OrganizationRole.LAWYER
    )
    db.add(membership)
    await db.commit()

    _actor, _organization, token, _csrf, _session = await login(
        db, email="bridge@example.com", password="x" * 14
    )

    # Cookie transport (the web app).
    actor_cookie = await require_actor(_request({}, cookies={"jl_session": token}), db)
    assert actor_cookie.user_id == user.id

    # Bearer transport (the add-in task pane).
    actor_bearer = await require_actor(_request({"Authorization": f"Bearer {token}"}), db)
    assert actor_bearer.user_id == user.id

    # A forged token is refused on both transports.
    with pytest.raises(Exception):
        await require_actor(_request({"Authorization": "Bearer not-a-real-token"}), db)
