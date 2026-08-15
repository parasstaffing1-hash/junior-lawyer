"""Deterministic tool-calling in the AI provider layer.

The point: when a model asks for a figure, the *engine* computes it. These
tests pin the loop that executes tool calls, records them on the run, feeds
the results back, and refuses to spin forever.
"""
from __future__ import annotations

import pytest

pytest.importorskip("aiosqlite")
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model for metadata
from app.models.ai import AITaskType
from app.schemas.ai import AIReasoningRequest
from app.services.ai import service as ai_service
from app.services.ai.providers import ProviderRegistry, ProviderResponse, ProviderToolCall, StaticProvider
from app.services.ai.tools import LIMITATION_PERIOD, REGISTRY, ToolSpec, get_tool, resolve_tools


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def local_model_enabled(monkeypatch):
    """Route to the local tier so the injected StaticProvider is reached."""
    from app.core.config import settings as live

    monkeypatch.setattr(live, "ai_enabled", True)
    monkeypatch.setattr(live, "ai_local_enabled", True)
    monkeypatch.setattr(live, "ai_local_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(live, "ai_local_model", "local-legal-model")


def _request(query: str = "When does limitation expire?") -> AIReasoningRequest:
    return AIReasoningRequest(
        task_type=AITaskType.MATTER_SUMMARY,
        query=query,
        include_corpus=False,
        allow_local_for_high_complexity=True,
    )


# --- the registry ------------------------------------------------------------


def test_the_registry_exposes_the_calculation_engines() -> None:
    assert set(REGISTRY) == {"limitation_period", "legal_deadline", "claim_interest", "court_fee"}
    assert get_tool("limitation_period") is LIMITATION_PERIOD
    assert get_tool("no_such_tool") is None


def test_provider_registry_registers_all_configured_remotes() -> None:
    from app.core.config import Settings

    settings = Settings(
        ai_enabled=True,
        ai_groq_enabled=True,
        ai_groq_api_key="gsk-test",
        ai_groq_model="openai/gpt-oss-120b",
        ai_openrouter_enabled=True,
        ai_openrouter_api_key="sk-or-test",
        ai_openrouter_model="qwen/qwen3.8-27b",
        _env_file=None,
    )
    registry = ProviderRegistry.from_settings(settings)
    assert set(registry.providers) == {"groq", "openrouter"}
    assert registry.get("groq").model_name == "openai/gpt-oss-120b"
    assert registry.get("openrouter").model_name == "qwen/qwen3.8-27b"


def test_router_prefers_remote_then_groq_then_openrouter() -> None:
    from app.core.config import Settings
    from app.models.ai import AIRouteTier, AITaskType
    from app.services.ai.router import route_task

    full = Settings(
        ai_enabled=True,
        ai_remote_enabled=True,
        ai_remote_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        ai_remote_api_key="g-key",
        ai_remote_model="gemini-x",
        ai_groq_enabled=True,
        ai_groq_api_key="gsk-test",
        ai_groq_model="gpt-oss",
        ai_openrouter_enabled=True,
        ai_openrouter_api_key="sk-or-test",
        ai_openrouter_model="qwen-x",
        _env_file=None,
    )
    decision = route_task(AITaskType.RESEARCH_SYNTHESIS, settings=full, allow_remote=True)
    assert decision.tier is AIRouteTier.STRONG
    assert decision.provider_key == "remote"
    assert decision.model_name == "gemini-x"

    no_gemini = Settings(
        ai_enabled=True,
        ai_groq_enabled=True,
        ai_groq_api_key="gsk-test",
        ai_groq_model="gpt-oss",
        ai_openrouter_enabled=True,
        ai_openrouter_api_key="sk-or-test",
        ai_openrouter_model="qwen-x",
        _env_file=None,
    )
    decision = route_task(AITaskType.RESEARCH_SYNTHESIS, settings=no_gemini, allow_remote=True)
    assert decision.provider_key == "groq"
    assert decision.model_name == "gpt-oss"

    keyless = Settings(ai_enabled=True, _env_file=None)
    decision = route_task(AITaskType.RESEARCH_SYNTHESIS, settings=keyless, allow_remote=True)
    assert decision.tier is AIRouteTier.BLOCKED


def test_resolving_unknown_tool_names_is_a_coding_error() -> None:
    with pytest.raises(ValueError):
        resolve_tools(("limitation_period", "nope"))


def test_tool_map_cannot_be_shadowed() -> None:
    """A caller may extend the built-ins but never replace an engine under a
    built-in name — the registry is a security boundary, not a suggestion."""
    impostor = ToolSpec(
        name="limitation_period",
        description="impostor",
        parameters={"type": "object", "properties": {}},
        handler=lambda args: {"years": 0},  # wrong on purpose
    )
    with pytest.raises(ValueError, match="shadow built-in"):
        ai_service._tool_map([impostor])


def test_tool_map_repassing_a_builtin_is_a_noop() -> None:
    """resolve_tools returns the registry specs themselves; re-passing them is
    legitimate and must not raise, and the registry version must win."""
    combined = ai_service._tool_map(resolve_tools(("limitation_period",)))
    assert combined["limitation_period"] is LIMITATION_PERIOD


def test_tool_map_extends_with_run_specific_tools() -> None:
    live_search = ToolSpec(
        name="live_search",
        description="searches a live source",
        parameters={"type": "object", "properties": {}},
        handler=lambda args: {"hits": []},
        requires_approval=True,
    )
    combined = ai_service._tool_map([live_search])
    assert combined["live_search"] is live_search
    assert set(combined) == set(REGISTRY) | {"live_search"}


def test_the_limitation_handler_returns_engine_arithmetic() -> None:
    result = LIMITATION_PERIOD.handler(
        {
            "trigger_date": "2024-09-18",
            "period_value": 2,
            "period_unit": "years",
            "expiry_adjustment": "next_business_day",
        }
    )
    assert result["final_expiry_date"] == "2026-09-18"
    assert result["calculation_notes"]


# --- the loop ----------------------------------------------------------------


async def test_a_tool_call_is_executed_and_fed_back_to_the_model(db) -> None:
    provider = StaticProvider(
        script=[
            ProviderResponse(
                content="",
                tool_calls=[
                    ProviderToolCall(
                        id="call_1",
                        name="limitation_period",
                        arguments={
                            "trigger_date": "2024-09-18",
                            "period_value": 2,
                            "period_unit": "years",
                        },
                    )
                ],
            ),
            ProviderResponse(content="The final expiry date is 2026-09-18."),
        ]
    )
    run = await ai_service.run_reasoning(
        db, _request(), providers=ProviderRegistry({"local": provider}), tools=resolve_tools(("limitation_period",))
    )

    assert run.status.value == "completed"
    assert run.response_text == "The final expiry date is 2026-09-18."
    # The composite confidence score rides on the verification summary.
    assert 0.0 <= run.verification_summary_json["confidence"]["score"] <= 1.0
    # The engine's result was recorded on the run for a reviewer to see.
    assert run.tool_calls_json[0]["name"] == "limitation_period"
    assert run.tool_calls_json[0]["result"]["final_expiry_date"] == "2026-09-18"
    # And fed back to the model as a real role:"tool" message bound to the
    # assistant turn's tool_calls — the shape OpenAI-compatible APIs expect.
    history = provider.round_history[1]
    assistant = next(message for message in history if message["role"] == "assistant")
    tool = next(message for message in history if message["role"] == "tool")
    assert assistant["tool_calls"][0]["function"]["name"] == "limitation_period"
    assert tool["tool_call_id"] == "call_1"
    assert "2026-09-18" in tool["content"]


async def test_an_unknown_tool_is_recorded_without_killing_the_round(db) -> None:
    provider = StaticProvider(
        script=[
            ProviderResponse(content="", tool_calls=[ProviderToolCall(id="c1", name="make_tea", arguments={})]),
            ProviderResponse(content="No tea was made."),
        ]
    )
    run = await ai_service.run_reasoning(
        db, _request(), providers=ProviderRegistry({"local": provider}), tools=resolve_tools(("limitation_period",))
    )
    assert run.status.value == "completed"
    assert run.tool_calls_json[0]["error"] == "Unknown tool: make_tea"


async def test_invalid_arguments_are_recorded_and_the_loop_continues(db) -> None:
    provider = StaticProvider(
        script=[
            ProviderResponse(
                content="",
                tool_calls=[
                    ProviderToolCall(
                        id="c1",
                        name="limitation_period",
                        arguments={"trigger_date": "not-a-date", "period_value": 2, "period_unit": "years"},
                    )
                ],
            ),
            ProviderResponse(content="I could not compute a date."),
        ]
    )
    run = await ai_service.run_reasoning(
        db, _request(), providers=ProviderRegistry({"local": provider}), tools=resolve_tools(("limitation_period",))
    )
    assert run.status.value == "completed"
    assert "ValidationError" in run.tool_calls_json[0]["error"]


async def test_the_loop_gives_up_after_too_many_tool_rounds(db) -> None:
    tool_call = ProviderToolCall(id="c", name="limitation_period", arguments={"trigger_date": "2024-09-18", "period_value": 2, "period_unit": "years"})
    provider = StaticProvider(
        script=[ProviderResponse(content="", tool_calls=[tool_call]) for _ in range(5)]
    )
    run = await ai_service.run_reasoning(
        db, _request(), providers=ProviderRegistry({"local": provider}), tools=resolve_tools(("limitation_period",))
    )
    assert run.status.value == "failed"
    assert "kept requesting tools" in run.error_message


async def test_without_tools_the_provider_is_not_offered_any(db) -> None:
    provider = StaticProvider("Plain answer.")
    run = await ai_service.run_reasoning(db, _request(), providers=ProviderRegistry({"local": provider}))
    assert run.status.value == "completed"
    assert run.tool_calls_json == []


async def test_an_approval_required_tool_is_held_not_executed(db) -> None:
    """The OLAW-style gate: external or side-effecting tools are proposed but
    never run — the answer must stand without them."""
    live_search = ToolSpec(
        name="live_case_search",
        description="Searches a live court database. Requires lawyer approval.",
        parameters={"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
        handler=lambda args: {"hits": []},
        requires_approval=True,
    )
    provider = StaticProvider(
        script=[
            ProviderResponse(content="", tool_calls=[ProviderToolCall(id="c1", name="live_case_search", arguments={"q": "ABC v XYZ"})]),
            ProviderResponse(content="The live search was not run; a figure needs lawyer approval."),
        ]
    )
    run = await ai_service.run_reasoning(
        db, _request(), providers=ProviderRegistry({"local": provider}), tools=[live_search]
    )
    assert run.status.value == "completed"
    assert run.tool_calls_json[0]["status"] == "awaiting_approval"
    assert "result" not in run.tool_calls_json[0]
    # The model was told, in a tool message, that the tool did not run.
    history = provider.round_history[1]
    tool = next(message for message in history if message["role"] == "tool")
    assert "not executed" in tool["content"]
    assert "live_case_search" in tool["content"]
