"""No endpoint is accidentally public.

Route-by-route auth is easy to get right and easy to lose: a new router gets
mounted without `require_actor`, or a dependency is dropped during a refactor,
and nothing fails because every test that exercises the route is already
authenticated. The result is a matter-data endpoint anyone can read.

This walks the real route table and calls every GET with no session at all.
Anything that answers 200 is either genuinely public and listed below, or a
disclosure.

GET only, deliberately: a POST without a body can fail validation before the
security dependency runs, so a 422 would prove nothing either way. GETs give an
unambiguous answer.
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
def client():
    """A schema-complete empty database.

    Against a stale local database an unprotected endpoint raises 500 instead
    of returning rows, which reads as "not a leak" when it is only a broken
    table. A correct empty schema removes that disguise: anything that answers
    200 here is genuinely reachable without a session.
    """
    with TemporaryDirectory() as tmp:
        url = f"sqlite+aiosqlite:///{Path(tmp).as_posix()}/surface.db"
        from app.db import session as session_module

        engine = create_async_engine(url, poolclass=NullPool)

        async def _create() -> None:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

        asyncio.run(_create())
        original = session_module.AsyncSessionLocal
        session_module.AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)
        from app.main import app

        try:
            yield TestClient(app)
        finally:
            session_module.AsyncSessionLocal = original

#: Endpoints that are public by design.
#:
#: `/health*` and `/api/v1/health/*` back the container probes — a load
#: balancer cannot authenticate. `/security/bootstrap` and `/auth/login` are
#: how an actor is obtained in the first place. The OpenAPI document describes
#: shapes, not data. Everything else must refuse an anonymous caller.
PUBLIC_PREFIXES = (
    "/health",
    "/api/v1/health",
    "/api/v1/security/bootstrap",
    "/api/v1/security/auth/login",
    # The deterministic calculators. They open no database session and read no
    # actor, so there is nothing behind them to disclose. `test_tools_stay_
    # stateless` below is what keeps that true.
    "/api/v1/tools",
    "/openapi.json",
    "/docs",
    "/redoc",
)


def _is_public(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") or path.startswith(p) for p in PUBLIC_PREFIXES)


def _concrete(path: str) -> str:
    """Substitute a syntactically valid UUID for each path parameter.

    The id does not need to exist. An unauthenticated request must be refused
    before the handler ever looks the row up — if it 404s instead of 401ing,
    that is itself a leak: it confirms which ids are absent.
    """
    out: list[str] = []
    for segment in path.split("/"):
        if segment.startswith("{") and segment.endswith("}"):
            out.append("00000000-0000-4000-8000-000000000000")
        else:
            out.append(segment)
    return "/".join(out)


def _get_routes() -> list[str]:
    from app.main import app

    paths: set[str] = set()
    for path, methods in app.openapi()["paths"].items():
        if "get" in methods:
            if not _is_public(path):
                paths.add(path)
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or set()
        if not path or "GET" not in methods:
            continue
        if _is_public(path):
            continue
        paths.add(path)
    return sorted(paths)


def test_there_are_routes_to_check() -> None:
    """Guards the guard: a broken enumeration would make this file vacuous."""
    routes = _get_routes()
    assert len(routes) > 100, f"only {len(routes)} GET routes found — enumeration is wrong"


def test_no_get_endpoint_serves_data_without_a_session(client: TestClient) -> None:
    leaked: list[str] = []
    errored: list[str] = []

    for path in _get_routes():
        try:
            response = client.get(_concrete(path))
        except Exception as exc:  # noqa: BLE001 - reported, not swallowed
            # A route that raises before answering cannot be shown to be
            # safe, so it is reported rather than passed over.
            errored.append(f"{path} -> {type(exc).__name__}: {exc}")
            continue
        if response.status_code == 200:
            leaked.append(f"{path} -> 200")

    report = "\n".join(leaked + errored)
    assert not leaked and not errored, (
        f"{len(leaked)} endpoint(s) answered without a session, "
        f"{len(errored)} could not be checked:\n{report}"
    )


def test_tools_stay_stateless() -> None:
    """The tools exemption is only safe while the tools hold no data.

    `/api/v1/tools/*` is reachable without a session. That is defensible today
    because not one tools route opens a database session or reads an actor —
    they are pure input-to-output calculators. The moment one starts reading
    stored data, the exemption becomes a disclosure, so this asserts the
    property rather than trusting it to stay true.
    """
    import pathlib

    tools_dir = pathlib.Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "tools"
    offenders: list[str] = []
    for module_path in sorted(tools_dir.glob("*.py")):
        source = module_path.read_text(encoding="utf-8")
        for needle in ("get_db", "get_current_actor", "AsyncSession"):
            if needle in source:
                offenders.append(f"{module_path.name}: references {needle}")

    detail = ('\n').join(offenders)
    assert not offenders, (
        "A tools route now touches stored data, so it can no longer be public. "
        "Remove it from PUBLIC_PREFIXES and protect the router:\n" + detail
    )
