"""End-to-end check that the tool-calling loop works against a real model.

Run after putting a Google AI Studio key in apps/api/.env as
``AI_REMOTE_API_KEY=...`` (the rest of the Gemini config is already there).

    .venv/Scripts/python.exe scripts/verify_gemini.py

Exit codes: 0 = the model really called limitation_period and the loop
terminated; 2 = no key configured; 1 = verification failed.
"""
from __future__ import annotations

import asyncio
import sys

from app.core.config import get_settings
from app.services.ai.providers import ProviderRegistry
from app.services.ai.service import _complete_with_tools, _tool_map
from app.services.ai.tools import LIMITATION_PERIOD

SYSTEM = (
    "You are a junior lawyer at an Indian law firm. When a question needs a "
    "number computed, call the provided tool and then summarise its output. "
    "Never invent dates or periods."
)
PROMPT = (
    "A limitation period of 2 years runs from 2024-09-18. "
    "What date does it expire, rolling any weekend expiry forward? "
    "Use the limitation_period tool to compute it."
)


async def main() -> int:
    settings = get_settings()
    if not settings.ai_remote_api_key:
        print("No AI_REMOTE_API_KEY set in apps/api/.env — nothing to verify.")
        print("Get a free key at https://aistudio.google.com/apikey, add it, then re-run.")
        return 2

    registry = ProviderRegistry.from_settings(settings)
    provider = registry.get("remote")
    if provider is None:
        print("Remote provider did not register — check AI_REMOTE_ENABLED/BASE_URL/MODEL in .env.")
        return 1

    print(f"Provider: {type(provider).__name__} | model: {settings.ai_remote_model}")
    tool_log: list[dict] = []
    result = await _complete_with_tools(
        provider=provider,
        system=SYSTEM,
        prompt=PROMPT,
        max_output_tokens=512,
        tool_schemas=[LIMITATION_PERIOD.schema()],
        tool_map=_tool_map([LIMITATION_PERIOD]),
        tool_log=tool_log,
    )
    print("tool calls recorded:", tool_log)
    print("final answer:", (result.content or "")[:400])

    calls = [entry for entry in tool_log if entry.get("name") == "limitation_period" and not entry.get("error")]
    if not calls:
        print("FAIL: the model never actually called limitation_period.")
        return 1
    # The engine, not the model, must have computed the expiry.
    expiry = calls[0].get("result") or calls[0].get("output")
    final = (expiry or {}).get("final_expiry_date") if isinstance(expiry, dict) else None
    print("engine result:", expiry)
    if not final:
        print("FAIL: tool call recorded but no engine result with a final_expiry_date.")
        return 1
    print(f"PASS: loop terminated, the model called the real limitation engine (final expiry {final}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
