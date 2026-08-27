"""Practice copilot: answer the lawyer's question, propose the next action.

A chat turn against one matter. The answer is grounded in the same matter
memory and rule engines the agent uses; when a provider is configured the
model writes it, otherwise a deterministic digest is composed from the record.
Action proposals are ordinary AgentActions: they sit at PENDING on the run the
turn created, and only a lawyer's decision on the existing approve endpoint
ever executes them. The copilot never acts.

Two boundaries are the same as everywhere else in the product: no provider
configured means the deterministic digest, and nothing runs without a recorded
human decision.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.actions import AgentActionType
from app.models.agent import (
    AgentRun,
    AgentRunStatus,
    AgentStep,
    AgentStepKind,
    AgentStepStatus,
)
from app.models.ai import AITaskType
from app.schemas.ai import AIReasoningRequest
from app.services import matters as matters_service
from app.services.agent import actions as actions_service
from app.services.agent import memory as memory_service
from app.services.ai import service as ai_service
from app.services.ai.tools import resolve_tools
from app.services.documents import service as documents_service
from app.services.intelligence import service as intelligence_service
from app.services.procedure import service as procedure_service


# --- intent detection --------------------------------------------------------
#
# The proposals are deterministic, not model-parsed: a message that asks for a
# deadline or a reminder maps to a typed action with a filled payload, and the
# lawyer's approval is what turns it into a service call. The model writes the
# answer; it never decides what to act on.


@dataclass(frozen=True)
class _Proposal:
    action_type: AgentActionType
    title: str
    rationale: str
    payload: dict


_TASK_HINTS = (
    "remind",
    "reminder",
    "schedule",
    "todo",
    "task",
    "follow up",
    "follow-up",
    "set up",
    "create a reminder",
)
_DEADLINE_HINTS = (
    "deadline",
    "due date",
    "limitation",
    "file by",
    "last date",
    "expiry",
    "expires",
)
_CLIENT_HINTS = (
    "client update",
    "update the client",
    "update client",
    "email the client",
    "tell the client",
    "intimate the client",
    "inform the client",
)
_TIME_HINTS = (
    "log time",
    "record time",
    "time entry",
    "add time",
    "bill",
    "time spent",
)
_TIME_PATTERN = re.compile(
    r"(?:(\d+)\s*(?:hours?|hrs?|h)\s*(?:and\s*)?)?(\d+)?\s*(?:minutes?|mins?|m)",
    re.IGNORECASE,
)


def _parse_dates(text: str) -> list[date]:
    """ISO dates, dd/mm/yyyy, and 'in N days'. Order follows the text."""
    found: list[date] = []
    for m in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text):
        try:
            found.append(date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            pass
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", text):
        try:
            found.append(date(int(m[3]), int(m[2]), int(m[1])))
        except ValueError:
            pass
    for m in re.finditer(r"\bin\s+(\d+)\s+days?\b", text, re.IGNORECASE):
        found.append(date.today() + timedelta(days=int(m[1])))
    return sorted(set(found))


def _propose_actions(message: str) -> list[_Proposal]:
    """Maps the message to typed proposals. Every payload matches what the
    existing handlers expect, so an approved action executes unchanged."""
    lower = message.casefold()
    dates = _parse_dates(message)
    subject = message.strip().replace("\n", " ")[:110]

    if any(hint in lower for hint in _DEADLINE_HINTS) and dates:
        return [
            _Proposal(
                action_type=AgentActionType.ADD_DEADLINE,
                title=f"Record deadline from copilot: {subject}",
                rationale=(
                    "The copilot turn asked about a deadline and named a date; "
                    "this proposal records it on the matter diary."
                ),
                payload={
                    "title": f"Copilot deadline: {subject}",
                    "trigger_date": dates[0].isoformat(),
                    "offset_days": 0,
                    "notes": message,
                },
            )
        ]
    if any(hint in lower for hint in _CLIENT_HINTS):
        return [
            _Proposal(
                action_type=AgentActionType.DRAFT_CLIENT_UPDATE,
                title=f"Draft client update: {subject}",
                rationale=(
                    "The copilot turn asked to keep the client informed; this "
                    "proposal drafts the update as a task the lawyer can run "
                    "with."
                ),
                payload={"topic": subject, "draft_hint": message},
            )
        ]
    time_match = _TIME_PATTERN.search(message)
    is_time_ask = any(hint in lower for hint in _TIME_HINTS) or bool(
        time_match and any(verb in lower for verb in ("log ", "record ", "bill ", "track "))
    )
    if is_time_ask:
        hours, minutes = None, None
        if time_match:
            hours = int(time_match.group(1)) if time_match.group(1) else None
            minutes = int(time_match.group(2)) if time_match.group(2) else None
        total = (hours or 0) * 60 + (minutes or 0)
        if total <= 0:
            total = 15  # a named amount beats a guess; a guess beats silence
        return [
            _Proposal(
                action_type=AgentActionType.LOG_TIME,
                title=f"Log time on this matter: {subject}",
                rationale=(
                    "The copilot turn asked to record time spent on this matter; "
                    "this proposal logs it once approved."
                ),
                payload={
                    "minutes": total,
                    "narrative": message,
                    "work_date": dates[0].isoformat() if dates else date.today().isoformat(),
                },
            )
        ]
    if any(hint in lower for hint in _TASK_HINTS):
        payload: dict = {"title": f"Copilot follow-up: {subject}", "description": message}
        if dates:
            payload["due_at"] = datetime.combine(dates[0], time(10, 0), tzinfo=UTC).isoformat()
        return [
            _Proposal(
                action_type=AgentActionType.CREATE_TASK,
                title=f"Create task from copilot: {subject}",
                rationale="The copilot turn asked to be reminded or tracked.",
                payload=payload,
            )
        ]
    return []


# --- deterministic digest ----------------------------------------------------


async def _digest(db: AsyncSession, matter_id: UUID) -> dict:
    matter = await matters_service.get_matter(db, matter_id)
    deadlines = await procedure_service.list_deadlines(db, matter_id=matter_id)
    agenda = await procedure_service.agenda(db, matter_id=matter_id, days=14)
    contradictions = await intelligence_service.list_contradictions(db, matter_id)
    documents = await documents_service.list_documents(db, matter_id)
    today = date.today()
    return {
        "title": matter.title,
        "case_number": matter.case_number or matter.reference_number,
        "court": matter.court_name or matter.jurisdiction,
        "client": matter.client_name,
        "status": str(matter.status),
        "deadline_count": len(deadlines),
        "expired_deadline_count": sum(
            1
            for d in deadlines
            if d.due_date is not None and (d.due_date - today).days < 0
        ),
        "due_in_14_days": [
            {"title": item.get("title"), "when": str(item.get("when")) if item.get("when") else None}
            for item in agenda
        ],
        "unresolved_contradiction_count": sum(
            1 for c in contradictions if str(c.status) != "resolved"
        ),
        "document_count": len(documents),
    }


def _compose_digest_answer(digest: dict) -> str:
    lines = [f"Here is what the file shows for {digest['title']}."]
    if digest["deadline_count"]:
        if digest["expired_deadline_count"]:
            lines.append(
                f"{digest['expired_deadline_count']} of {digest['deadline_count']} recorded "
                "deadlines have already passed — limitation is the first thing to check."
            )
        else:
            lines.append(f"{digest['deadline_count']} deadlines are recorded; none are past due.")
    else:
        lines.append("No limitation or procedural deadline is recorded on this matter.")
    if digest["due_in_14_days"]:
        items = ", ".join(
            f"{i['title']}" + (f" ({i['when']})" if i["when"] else "")
            for i in digest["due_in_14_days"][:6]
        )
        lines.append(f"Due in the next 14 days: {items}.")
    else:
        lines.append("Nothing is due in the next 14 days on this matter.")
    if digest["unresolved_contradiction_count"]:
        lines.append(
            f"{digest['unresolved_contradiction_count']} unresolved contradictions remain on "
            "the file — they will be the other side's openings."
        )
    else:
        lines.append("No unresolved contradictions are recorded.")
    lines.append(f"{digest['document_count']} documents are on the matter.")
    lines.append(
        "No AI provider was configured for this run, so this digest was assembled from the "
        "record rather than written by a model."
    )
    return "\n".join(lines)


# --- chat --------------------------------------------------------------------


async def chat(
    db: AsyncSession,
    *,
    matter_id: UUID,
    message: str,
    output_language: str = "en",
    allow_remote: bool = False,
) -> dict:
    """One copilot turn: answer, then propose actions, then stop.

    The turn is recorded as an AgentRun (recipe ``copilot``) so its proposals
    flow through the existing approval gate unchanged — a lawyer approves them
    on the same endpoint every other agent action uses.
    """
    matter = await matters_service.get_matter(db, matter_id)
    digest = await _digest(db, matter_id)
    # Keep the derived memory snapshot fresh for the next agent run even
    # though this turn reads the live services directly.
    await memory_service.refresh(db, matter_id)
    ai_status = await ai_service.provider_status()
    ai_on = bool(ai_status.get("local_enabled")) or bool(
        ai_status.get("remote_enabled") and allow_remote
    )

    run = AgentRun(
        matter_id=matter_id,
        recipe="copilot",
        title=f"Copilot: {message.strip()[:110]}",
        status=AgentRunStatus.AWAITING_APPROVAL,
        output_language=output_language,
        ai_available=ai_on,
        plan_json=[],
    )
    db.add(run)
    await db.flush()

    step = AgentStep(
        run_id=run.id,
        ordinal=0,
        step_key="copilot_answer",
        label="Copilot answer",
        kind=AgentStepKind.AI if ai_on else AgentStepKind.DETERMINISTIC,
        status=AgentStepStatus.PENDING,
    )
    db.add(step)
    await db.flush()

    ai_run_id = None
    if ai_on:
        try:
            ai_run = await ai_service.run_reasoning(
                db,
                AIReasoningRequest(
                    matter_id=matter_id,
                    task_type=AITaskType.MATTER_SUMMARY,
                    query=(
                        f"The lawyer asked: {message}\n\n"
                        f"Matter: {matter.title}. Status: {digest['status']}. "
                        f"Court: {digest['court']}. Client: {digest['client']}.\n"
                        f"Recorded deadlines: {digest['deadline_count']} "
                        f"({digest['expired_deadline_count']} expired).\n"
                        f"Due in the next 14 days: {digest['due_in_14_days'] or 'none'}.\n"
                        f"Unresolved contradictions: {digest['unresolved_contradiction_count']}.\n"
                        f"Documents on file: {digest['document_count']}.\n"
                        "Answer the question from the record. You may call the "
                        "limitation_period, legal_deadline, claim_interest and court_fee "
                        "tools for any arithmetic; the engines are authoritative and you "
                        "only summarise their output. Do not invent facts the record does "
                        "not show; say when the file does not answer the question."
                    ),
                    output_language=output_language,
                    allow_remote=allow_remote,
                ),
                tools=resolve_tools(("limitation_period", "legal_deadline", "claim_interest", "court_fee")),
            )
            ai_run_id = ai_run.id
            answer = ai_run.response_text or "The model returned no answer."
            mode = "ai"
            step.ai_run_id = ai_run.id
            step.output_json = {
                "response_text": answer,
                "verification_status": str(ai_run.verification_status),
                "mode": mode,
            }
        except Exception as exc:  # noqa: BLE001 - fall back to the digest, record why
            answer = _compose_digest_answer(digest)
            mode = "deterministic"
            step.output_json = {"response_text": answer, "mode": mode, "error": f"{type(exc).__name__}: {exc}"}
    else:
        answer = _compose_digest_answer(digest)
        mode = "deterministic"
        step.output_json = {"response_text": answer, "mode": mode}

    step.status = AgentStepStatus.COMPLETED
    step.completed_at = datetime.now(UTC)

    proposals = _propose_actions(message)
    proposed_rows = []
    for proposal in proposals:
        row = await actions_service.propose_action(
            db,
            run=run,
            step_id=step.id,
            action_type=proposal.action_type,
            title=proposal.title,
            rationale=proposal.rationale,
            payload=proposal.payload,
            proposed_by="copilot",
        )
        proposed_rows.append(row)

    run.summary_json = {
        "answer": answer,
        "mode": mode,
        "proposed_action_count": len(proposed_rows),
    }
    run.completed_at = datetime.now(UTC)
    await db.commit()

    return {
        "run_id": run.id,
        "answer": answer,
        "mode": mode,
        "ai_run_id": ai_run_id,
        "proposed_actions": [
            {
                "id": row.id,
                "action_type": row.action_type,
                "title": row.title,
                "rationale": row.rationale,
                "target_service": row.target_service,
                "status": str(row.status),
            }
            for row in proposed_rows
        ],
    }
