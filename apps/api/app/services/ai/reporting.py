"""Render an AI run as one grounded Markdown document.

Pattern borrowed from OpenContracts' `ResearchReport`: the run already
records the answer, its sources, per-claim support, resolved citations and
the tool-call log — the report simply makes all of it visible in a single
readable document with footnote citations, so a lawyer reviews the same
shape they would print. Nothing here is generative; it is a projection of
what the run already recorded.
"""
from __future__ import annotations

from app.models.ai import AIClaimStatus


def render_run_markdown(run) -> str:
    lines: list[str] = [
        f"# {run.task_type.value.replace('_', ' ').title()}",
        "",
        f"**Query:** {run.query}",
    ]
    if run.provider_key and run.model_name:
        lines.append(f"**Model:** {run.model_name} ({run.provider_key})")
    lines.append(f"**Verification:** {run.verification_status.value}")
    confidence = (run.verification_summary_json or {}).get("confidence")
    if isinstance(confidence, dict) and "score" in confidence:
        parts = confidence.get("components") or {}
        lines.append(
            f"**Confidence:** {confidence['score']:.2f} "
            f"(support {parts.get('support', 0.0):.2f} · citation {parts.get('citation', 0.0):.2f} · "
            f"source integrity {parts.get('source_integrity', 0.0):.2f} · coverage {parts.get('coverage', 0.0):.2f})"
        )
    lines += ["", "## Answer", "", run.response_text or "(no answer recorded)", ""]

    sources = sorted(getattr(run, "sources", None) or [], key=lambda source: source.ordinal)
    if sources:
        lines.append("## Sources")
        for source in sources:
            locator = f" — {source.locator}" if source.locator else ""
            url = f" <{source.source_url}>" if source.source_url else ""
            lines.append(f"- **[S{source.ordinal}]** {source.title}{locator}{url}")
        lines.append("")

    tool_calls = getattr(run, "tool_calls_json", None) or []
    if tool_calls:
        lines.append("## Tool calls")
        for call in tool_calls:
            if "result" in call:
                status, body = "ok", call.get("result")
            elif call.get("status") == "awaiting_approval":
                status, body = "awaiting approval", call.get("note", "not executed")
            else:
                status, body = "error", call.get("error") or "unknown"
            lines.append(f"- `{call.get('name')}` ({status}): `{call.get('arguments')}` → {body}")
        lines.append("")

    claims = getattr(run, "claims", None) or []
    if claims:
        counts = {status.value: 0 for status in AIClaimStatus}
        for claim in claims:
            counts[claim.status.value] = counts.get(claim.status.value, 0) + 1
        lines.append("## Claim audit")
        lines.append(
            f"- {counts[AIClaimStatus.SUPPORTED.value]} supported · "
            f"{counts[AIClaimStatus.WEAK_SUPPORT.value]} weak support · "
            f"{counts[AIClaimStatus.UNCITED.value]} uncited · "
            f"{counts[AIClaimStatus.INVALID_SOURCE.value]} invalid source · "
            f"{counts[AIClaimStatus.NON_SUBSTANTIVE.value]} non-substantive"
        )
        for claim in claims:
            if claim.substantive and claim.status not in (AIClaimStatus.SUPPORTED,):
                note = f" — {claim.explanation}" if claim.explanation else ""
                lines.append(f"  - ⚠ {claim.claim_text} ({claim.status.value}{note})")
        lines.append("")

    citations = getattr(run, "citations", None) or []
    if citations:
        lines.append("## Reported citations")
        for citation in citations:
            lines.append(f"- `{citation.raw_citation}` → {citation.status.value}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
