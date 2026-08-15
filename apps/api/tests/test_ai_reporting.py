"""The OpenContracts ResearchReport pattern: one run rendered as one grounded
Markdown document — answer, sources, claims, citations and tool calls. The
renderer is a pure projection of what the run already recorded; nothing here
is generative.
"""
from __future__ import annotations

from types import SimpleNamespace

from app.models.ai import AIClaimStatus, AICitationStatus
from app.services.ai.reporting import render_run_markdown


def _run():
    return SimpleNamespace(
        task_type=SimpleNamespace(value="matter_summary"),
        query="When does limitation expire?",
        provider_key="local",
        model_name="local-legal-model",
        verification_status=SimpleNamespace(value="warnings"),
        verification_summary_json={
            "confidence": {
                "score": 0.62,
                "components": {"support": 0.5, "citation": 1.0, "source_integrity": 1.0, "coverage": 0.5},
            }
        },
        response_text="The expiry date is 2026-09-18. [S1]",
        sources=[
            SimpleNamespace(
                ordinal=1, title="Limitation Act, 1963 — s. 18", locator="Section 18",
                source_url="https://example.in/act/limitation",
            )
        ],
        tool_calls_json=[
            {
                "name": "limitation_period",
                "arguments": {"period_value": 2, "period_unit": "years"},
                "result": {"final_expiry_date": "2026-09-18"},
            }
        ],
        claims=[
            SimpleNamespace(
                substantive=True, status=AIClaimStatus.UNCITED,
                claim_text="The expiry date is 2026-09-18.",
                explanation="Substantive proposition has no inline source marker.",
            )
        ],
        citations=[SimpleNamespace(raw_citation="2024 INSC 321", status=AICitationStatus.RESOLVED)],
    )


def test_report_leads_with_the_answer_and_the_verdict() -> None:
    report = render_run_markdown(_run())
    assert report.startswith("# Matter Summary")
    assert "**Query:** When does limitation expire?" in report
    assert "**Verification:** warnings" in report
    assert "**Confidence:** 0.62" in report
    assert "## Answer" in report
    assert "The expiry date is 2026-09-18. [S1]" in report


def test_report_lists_sources_as_footnotes() -> None:
    report = render_run_markdown(_run())
    assert "## Sources" in report
    assert "**[S1]** Limitation Act, 1963 — s. 18 — Section 18" in report
    assert "<https://example.in/act/limitation>" in report


def test_report_shows_the_tool_call_log_with_status() -> None:
    report = render_run_markdown(_run())
    assert "## Tool calls" in report
    assert "`limitation_period` (ok)" in report
    assert "2026-09-18" in report


def test_report_flags_weak_claims_and_citations() -> None:
    report = render_run_markdown(_run())
    assert "## Claim audit" in report
    assert "⚠ The expiry date is 2026-09-18. (uncited" in report
    assert "## Reported citations" in report
    assert "`2024 INSC 321` → resolved" in report


def test_report_survives_an_empty_run() -> None:
    run = SimpleNamespace(
        task_type=SimpleNamespace(value="matter_summary"),
        query="Anything?",
        provider_key=None,
        model_name=None,
        verification_status=SimpleNamespace(value="not_run"),
        verification_summary_json={},
        response_text=None,
        sources=[],
        tool_calls_json=[],
        claims=[],
        citations=[],
    )
    report = render_run_markdown(run)
    assert "(no answer recorded)" in report
    assert "## Claim audit" not in report
    assert "## Tool calls" not in report
