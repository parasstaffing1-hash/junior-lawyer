"""Agent actions: propose, approve, execute.

An action is a typed proposal against a firm system. Nothing runs at proposal
time; the run stops, the lawyer approves, and only then does the handler call
the target service. Every execution writes the outcome back onto the action
row, which doubles as the audit trail.

Handlers are the only place a payload becomes a service call. They live here
rather than in the step executor so the boundary is one file you can read: if
a handler calls something, it is on this list.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.actions import AgentAction, AgentActionStatus, AgentActionType
from app.models.agent import AgentRun, AgentRunStatus
from app.models.crm import MatterClientLink
from app.models.matter import Matter, MatterApplication, MatterApplicationStatus
from app.schemas.billing import InvoiceCreate
from app.schemas.crm import TimeEntryCreate
from app.schemas.operations import WorkflowTaskCreate
from app.schemas.procedure import HearingCreate, MatterDeadlineCreate
from app.services.billing.service import create_invoice as billing_create_invoice
from app.services.crm.service import add_time_entry as crm_add_time_entry
from app.services.operations.service import create_task as ops_create_task
from app.services.procedure.service import create_hearing as procedure_create_hearing
from app.services.procedure.service import create_manual_deadline
from app.services.security.context import ActorContext


async def _get_action(db: AsyncSession, action_id: UUID) -> AgentAction:
    action = await db.get(AgentAction, action_id)
    if not action:
        raise HTTPException(404, "Agent action not found")
    return action


async def list_actions(db: AsyncSession, run_id: UUID) -> list[AgentAction]:
    return list(
        (await db.scalars(select(AgentAction).where(AgentAction.run_id == run_id).order_by(AgentAction.created_at))).all()
    )


async def propose_action(
    db: AsyncSession,
    *,
    run: AgentRun,
    step_id: UUID | None,
    action_type: AgentActionType,
    title: str,
    rationale: str | None,
    payload: dict,
    proposed_by: str,
) -> AgentAction:
    """Records a proposal. Never executes — the boundary is the approve call."""
    target_service = {
        AgentActionType.ADD_DEADLINE: "procedure",
        AgentActionType.CREATE_TASK: "operations",
        AgentActionType.DRAFT_CLIENT_UPDATE: "crm",
        AgentActionType.REQUEST_DOCUMENT: "crm",
        AgentActionType.UPDATE_MATTER_STAGE: "matters",
        AgentActionType.CREATE_INVOICE: "billing",
        AgentActionType.CREATE_FOLLOW_UP: "operations",
        AgentActionType.CREATE_HEARING: "procedure",
        AgentActionType.CREATE_APPLICATION: "matters",
        AgentActionType.LOG_TIME: "crm",
    }[action_type]
    row = AgentAction(
        run_id=run.id,
        matter_id=run.matter_id,
        step_id=step_id,
        action_type=action_type,
        title=title,
        rationale=rationale,
        target_service=target_service,
        payload_json=payload,
        status=AgentActionStatus.PENDING,
        metadata_json={"proposed_by": proposed_by},
    )
    db.add(row)
    await db.flush()
    return row


async def approve_and_execute(
    db: AsyncSession,
    actor: ActorContext,
    action_id: UUID,
    *,
    approved: bool,
    notes: str | None = None,
) -> AgentAction:
    """The lawyer's decision. Approval executes the handler; rejection records
    the decision. Either way the run can move on — but only an approved action
    ever touches another service."""
    action = await _get_action(db, action_id)
    if action.status not in {AgentActionStatus.PENDING}:
        raise HTTPException(409, f"Action already decided ({action.status.value})")
    run = await db.get(AgentRun, action.run_id)
    if not run:
        raise HTTPException(404, "Agent run not found")
    if run.status is AgentRunStatus.RUNNING:
        raise HTTPException(409, "Run has not finished; actions cannot be decided yet")

    if not approved:
        action.status = AgentActionStatus.REJECTED
        action.metadata_json = {**(action.metadata_json or {}), "decision_note": notes}
        await db.commit()
        return action

    # Record the decision first, durably, before any service call. If the
    # handler then fails, its partial writes are rolled back but the human
    # decision survives — that is the product guarantee.
    action.approved_by = actor.display_name
    action.approved_at = datetime.now(UTC)
    action.executed_at = datetime.now(UTC)
    action.status = AgentActionStatus.APPROVED
    await db.commit()

    try:
        result = await _HANDLERS[action.action_type](db, actor, action)
        action.status = AgentActionStatus.EXECUTED
        action.result_json = {"ok": True, **result}
        await db.commit()
    except Exception as exc:  # noqa: BLE001 - recorded on the action, run continues
        # The handler may have written partial rows before failing. Roll them
        # back so the file never shows work that this action records as
        # failed. The action row was committed above and is untouched by this
        # rollback.
        await db.rollback()
        action.status = AgentActionStatus.FAILED
        action.result_json = {"ok": False}
        action.error_message = f"{type(exc).__name__}: {exc}"
        await db.commit()
    await db.refresh(action)
    return action


# --- handlers ----------------------------------------------------------------


async def _h_add_deadline(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    matter = await db.get(Matter, action.matter_id)
    if not matter:
        raise HTTPException(404, "Matter not found")
    payload = MatterDeadlineCreate(
        title=p["title"],
        trigger_date=date.fromisoformat(p["trigger_date"]),
        offset_days=int(p["offset_days"]),
        notes=p.get("notes"),
    )
    row = await create_manual_deadline(db, action.matter_id, payload)
    return {"deadline_id": str(row.id), "due_date": row.due_date.isoformat()}


async def _h_create_task(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    due_at = None
    if p.get("due_at"):
        due_at = datetime.fromisoformat(p["due_at"])
    payload = WorkflowTaskCreate(
        matter_id=action.matter_id,
        title=p["title"],
        description=p.get("description"),
        due_at=due_at,
    )
    row = await ops_create_task(db, actor, payload)
    return {"task_id": str(row.id)}


async def _h_draft_client_update(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    """A client update is a task against the CRM, not an email send — the
    sending boundary stays with the lawyer."""
    p = action.payload_json
    payload = WorkflowTaskCreate(
        matter_id=action.matter_id,
        title=f"Draft client update: {p.get('topic', 'status update')}",
        description=p.get("draft_hint"),
    )
    row = await ops_create_task(db, actor, payload)
    return {"task_id": str(row.id), "kind": "client_update"}


async def _h_request_document(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    payload = WorkflowTaskCreate(
        matter_id=action.matter_id,
        title=f"Request document: {p.get('document', 'unspecified document')}",
        description=p.get("request_to"),
    )
    row = await ops_create_task(db, actor, payload)
    return {"task_id": str(row.id), "kind": "document_request"}


async def _h_update_matter_stage(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    from app.models.matter import MatterStatus

    matter = await db.get(Matter, action.matter_id)
    if not matter:
        raise HTTPException(404, "Matter not found")
    status = MatterStatus(action.payload_json.get("status", "active"))
    matter.status = status
    await db.commit()
    return {"matter_id": str(matter.id), "status": status.value}


async def _h_create_invoice(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    client_id = p.get("client_id")
    if client_id is None:
        link = await db.scalar(
            select(MatterClientLink.client_id).where(MatterClientLink.matter_id == action.matter_id).limit(1)
        )
        client_id = str(link) if link else None
    if client_id is None:
        raise HTTPException(409, "No client is linked to this matter; an invoice cannot be created")
    payload = InvoiceCreate(
        client_id=UUID(client_id),
        matter_id=action.matter_id,
        currency=p.get("currency", "INR"),
        notes=p.get("description"),
    )
    row = await billing_create_invoice(db, actor, payload)
    return {"invoice_id": str(row.id)}


async def _h_create_follow_up(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    due = (datetime.now(UTC) + timedelta(days=int(p.get("days", 7)))).date()
    payload = WorkflowTaskCreate(
        matter_id=action.matter_id,
        title=f"Follow up: {p.get('topic', 'matter')}",
        description=p.get("notes"),
        due_at=datetime.combine(due, time(10, 0), tzinfo=UTC),
    )
    row = await ops_create_task(db, actor, payload)
    return {"task_id": str(row.id), "due_date": due.isoformat()}


async def _h_create_hearing(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    payload = HearingCreate(
        matter_id=action.matter_id,
        scheduled_for=datetime.fromisoformat(p["scheduled_for"]),
        purpose=p.get("purpose"),
        court_name=p.get("court_name"),
    )
    row = await procedure_create_hearing(db, payload)
    return {"hearing_id": str(row.id)}


async def _h_log_time(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    """Logs time against the matter. The minutes and narrative came from the
    proposal payload; the work_date defaults to today when the proposal did
    not name one."""
    p = action.payload_json
    payload = TimeEntryCreate(
        matter_id=action.matter_id,
        work_date=date.fromisoformat(p["work_date"]) if p.get("work_date") else date.today(),
        minutes=int(p["minutes"]),
        narrative=p.get("narrative") or "Time logged via agent proposal",
    )
    row = await crm_add_time_entry(db, actor, payload)
    return {"time_entry_id": str(row.id), "work_date": row.work_date.isoformat(), "minutes": row.minutes}


async def _h_create_application(db: AsyncSession, actor: ActorContext, action: AgentAction) -> dict:
    p = action.payload_json
    row = MatterApplication(
        matter_id=action.matter_id,
        application_type=p["application_type"],
        title=p["title"],
        status=MatterApplicationStatus(p.get("status", "filed")),
        relief_sought=p.get("relief_sought"),
        filed_on=date.fromisoformat(p["filed_on"]) if p.get("filed_on") else None,
        next_date=date.fromisoformat(p["next_date"]) if p.get("next_date") else None,
        metadata_json={"source": "agent_action"},
    )
    db.add(row)
    await db.flush()
    return {"application_id": str(row.id)}


_HANDLERS: dict[AgentActionType, object] = {
    AgentActionType.ADD_DEADLINE: _h_add_deadline,
    AgentActionType.CREATE_TASK: _h_create_task,
    AgentActionType.DRAFT_CLIENT_UPDATE: _h_draft_client_update,
    AgentActionType.REQUEST_DOCUMENT: _h_request_document,
    AgentActionType.UPDATE_MATTER_STAGE: _h_update_matter_stage,
    AgentActionType.CREATE_INVOICE: _h_create_invoice,
    AgentActionType.CREATE_FOLLOW_UP: _h_create_follow_up,
    AgentActionType.CREATE_HEARING: _h_create_hearing,
    AgentActionType.CREATE_APPLICATION: _h_create_application,
    AgentActionType.LOG_TIME: _h_log_time,
}
