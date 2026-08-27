"""The agent executor.

Runs a recipe's steps in order against one matter and stops. Nothing here
writes to the matter, files anything, or sends anything — a completed run sits
at AWAITING_APPROVAL until a lawyer accepts or rejects it. That boundary is the
point of the design, not a limitation of it.

Two rules keep the output honest:

* A deterministic step calls a rule engine and either produces a result or
  fails. It never guesses.
* An AI step is *skipped*, not failed, when no provider is configured, and the
  run records that it was skipped. A report missing its AI half says so rather
  than reading as complete.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from string import Template
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import (
    AgentRecipe,
    AgentRun,
    AgentRunStatus,
    AgentStep,
    AgentStepKind,
    AgentStepStatus,
)
from app.models.case_lookup import SavedCase, SavedCaseOrder
from app.models.evidence import IssueAuthorityLink, LitigationIssue
from app.models.matter import MatterApplication, MatterApplicationStatus
from app.models.medical import DamagesLedger, MedicalChronology, MedicalGap
from app.models.procedure import HearingDirection
from app.models.ai import AITaskType
from app.schemas.ai import AIReasoningRequest
from app.services import matters as matters_service
from app.services.agent import memory as memory_service
from app.services.agent.recipes import RECIPES, RecipeSpec, StepSpec, get_recipe
from app.services.ai import service as ai_service
from app.services.ai.tools import resolve_tools
from app.services.documents import service as documents_service
from app.services.evidence import standing as standing_service
from app.services.intelligence import service as intelligence_service
from app.services.procedure import service as procedure_service


async def _ai_available(*, allow_remote: bool) -> bool:
    """Whether an AI step can actually reach a model on this run.

    A configured remote provider is not enough: the router refuses remote
    execution unless the caller opted in, so counting it as available here
    would send every AI step to a BLOCKED route and report it as a failure
    rather than the deliberate skip it is.
    """
    status = await ai_service.provider_status()
    if status.get("local_enabled"):
        return True
    return bool(status.get("remote_enabled") and allow_remote)


# --- deterministic steps ----------------------------------------------------
#
# Each returns the dict stored on the step. Shapes are per-step and rendered by
# the UI, so they stay close to what a reader needs rather than being forced
# into one envelope.


async def _step_matter_brief(db: AsyncSession, matter_id: UUID) -> dict:
    matter = await matters_service.get_matter(db, matter_id)
    documents = await documents_service.list_documents(db, matter_id)
    return {
        "title": matter.title,
        "case_number": matter.case_number or matter.reference_number,
        "court": matter.court_name or matter.jurisdiction,
        "client": matter.client_name,
        "status": str(matter.status),
        "primary_language": str(matter.primary_language),
        "document_count": len(documents),
        "documents_ready": sum(
            1 for d in documents if str(getattr(d, "processing_status", "")) == "ready"
        ),
    }


async def _step_procedural_history(db: AsyncSession, matter_id: UUID) -> dict:
    timeline = await intelligence_service.list_timeline(db, matter_id)
    events = [
        {
            "on": e.event_date.isoformat() if e.event_date else None,
            "label": e.title,
            "kind": e.event_type,
        }
        for e in timeline
    ]
    return {"event_count": len(events), "events": events[-25:]}


async def _step_limitation(db: AsyncSession, matter_id: UUID) -> dict:
    """Reports the recorded limitation deadlines rather than inferring which
    article applies. Choosing the article is a lawyer's call; the engine only
    does the arithmetic once someone has made it."""
    deadlines = await procedure_service.list_deadlines(db, matter_id=matter_id)
    today = date.today()
    rows = []
    for d in deadlines:
        due = d.due_date
        rows.append(
            {
                "label": d.title,
                "due_on": due.isoformat() if due else None,
                "days_remaining": (due - today).days if due else None,
                "status": str(procedure_service.deadline_status(d, today)),
            }
        )
    expired = [r for r in rows if r["days_remaining"] is not None and r["days_remaining"] < 0]
    return {
        "deadline_count": len(rows),
        "expired_count": len(expired),
        "deadlines": rows,
        "note": None
        if rows
        else "No limitation or procedural deadline recorded on this matter.",
    }


async def _step_upcoming(db: AsyncSession, matter_id: UUID) -> dict:
    agenda = await procedure_service.agenda(db, matter_id=matter_id, days=14)
    return {
        "window_days": 14,
        "item_count": len(agenda),
        "items": [
            {
                "kind": item.get("kind"),
                "title": item.get("title"),
                "when": str(item.get("when")) if item.get("when") is not None else None,
                "requires_review": bool(item.get("requires_review")),
            }
            for item in agenda
        ],
    }


async def _step_standing(db: AsyncSession, matter_id: UUID) -> dict:
    """Per-issue rollup over the evidence graph: where the file stands weakest.

    This describes the file as recorded, not the likely outcome — the same
    disclaimer the standing screen carries.
    """
    rows = await standing_service.compute_issue_standing(db, matter_id)
    weak = [
        r for r in rows
        if r["evidence_recorded"] and r["support_ratio"] is not None and r["support_ratio"] < 0.5
    ]
    return {
        "issue_count": len(rows),
        "weak_issue_count": len(weak),
        "issues": [
            {
                "code": r["code"],
                "title": r["title"],
                "support_ratio": r["support_ratio"],
                "supporting_count": r["supporting_count"],
                "contradicting_count": r["contradicting_count"],
                "open_gap_count": len(r["open_gaps"]),
            }
            for r in rows[:15]
        ],
        "weak_issues": [
            {"code": r["code"], "title": r["title"], "support_ratio": r["support_ratio"]} for r in weak
        ],
        "note": None
        if rows
        else "No litigation issues recorded yet, so standing cannot be assessed.",
    }


async def _step_gaps(db: AsyncSession, matter_id: UUID) -> dict:
    contradictions = await intelligence_service.list_contradictions(db, matter_id)
    review_items = await intelligence_service.list_review_items(db, matter_id)
    unresolved = [c for c in contradictions if str(c.status) != "resolved"]
    return {
        "unresolved_contradiction_count": len(unresolved),
        "review_item_count": len(review_items),
        "contradictions": [
            {"label": c.label, "severity": str(c.severity), "explanation": c.explanation}
            for c in unresolved[:10]
        ],
        "review_items": [{"label": r.title, "reason": r.reason} for r in review_items[:10]],
    }


async def _step_latest_orders(db: AsyncSession, matter_id: UUID) -> dict:
    """Recent court orders and open directions on the matter."""
    saved = list(
        (
            await db.execute(
                select(SavedCaseOrder)
                .join(SavedCase, SavedCase.id == SavedCaseOrder.saved_case_id)
                .where(SavedCase.matter_id == matter_id)
                .order_by(SavedCaseOrder.order_date.desc())
            )
        ).scalars().all()
    )
    directions = list(
        (
            await db.execute(
                select(HearingDirection)
                .where(HearingDirection.matter_id == matter_id)
                .order_by(HearingDirection.created_at.desc())
            )
        ).scalars().all()
    )
    orders = [
        {
            "date": o.order_date.isoformat() if o.order_date else None,
            "title": o.title,
            "order_type": o.order_type,
        }
        for o in saved[:10]
    ]
    open_directions = [
        {
            "text": d.text,
            "due_date": d.due_date.isoformat() if d.due_date else None,
            "status": str(d.status),
        }
        for d in directions
        if str(d.status) == "open"
    ][:10]
    return {
        "order_count": len(orders),
        "orders": orders,
        "open_direction_count": len(open_directions),
        "directions": open_directions,
        "note": None
        if (orders or open_directions)
        else "No court orders or open directions recorded on this matter yet.",
    }


async def _step_pending_applications(db: AsyncSession, matter_id: UUID) -> dict:
    """Interlocutory applications awaiting the court's attention."""
    rows = list(
        (
            await db.execute(
                select(MatterApplication)
                .where(
                    MatterApplication.matter_id == matter_id,
                    MatterApplication.status.in_(
                        [
                            MatterApplicationStatus.FILED,
                            MatterApplicationStatus.PENDING,
                            MatterApplicationStatus.LISTED,
                        ]
                    ),
                )
                .order_by(MatterApplication.next_date.is_(None), MatterApplication.next_date)
            )
        ).scalars().all()
    )
    return {
        "pending_count": len(rows),
        "applications": [
            {
                "title": r.title,
                "application_type": r.application_type,
                "status": str(r.status),
                "filed_on": r.filed_on.isoformat() if r.filed_on else None,
                "next_date": r.next_date.isoformat() if r.next_date else None,
                "relief_sought": r.relief_sought,
            }
            for r in rows
        ],
        "note": None if rows else "No pending interlocutory applications recorded.",
    }


async def _step_medical_chronology(db: AsyncSession, matter_id: UUID) -> dict:
    """Date-ordered medical timeline for a personal-injury matter."""
    events = list(
        (
            await db.execute(
                select(MedicalChronology)
                .where(MedicalChronology.matter_id == matter_id)
                .order_by(
                    MedicalChronology.event_date.is_(None),
                    MedicalChronology.event_date,
                )
            )
        ).scalars().all()
    )
    return {
        "event_count": len(events),
        "events": [
            {
                "on": e.event_date.isoformat() if e.event_date else None,
                "category": e.category,
                "title": e.title,
                "description": e.description,
            }
            for e in events[:60]
        ],
        "note": None if events else "No medical records posted yet — the chronology is empty.",
    }


async def _step_medical_gaps(db: AsyncSession, matter_id: UUID) -> dict:
    """Missing-record findings: intervals with no supporting document."""
    gaps = list(
        (
            await db.execute(
                select(MedicalGap).where(MedicalGap.matter_id == matter_id)
            )
        ).scalars().all()
    )
    return {
        "gap_count": len(gaps),
        "critical_count": sum(1 for g in gaps if str(g.severity) == "critical"),
        "gaps": [
            {
                "severity": str(g.severity),
                "title": g.title,
                "from_date": g.from_date.isoformat() if g.from_date else None,
                "to_date": g.to_date.isoformat() if g.to_date else None,
            }
            for g in gaps[:20]
        ],
        "note": None if gaps else "No missing-record gaps detected — run the medical gap scan to be sure.",
    }


async def _step_damages_ledger(db: AsyncSession, matter_id: UUID) -> dict:
    """The damages ledger: every posted line with its source and basis."""
    rows = list(
        (
            await db.execute(
                select(DamagesLedger)
                .where(DamagesLedger.matter_id == matter_id)
                .order_by(DamagesLedger.created_at.asc())
            )
        ).scalars().all()
    )
    from decimal import Decimal

    total = sum((r.amount for r in rows), Decimal("0"))
    return {
        "line_count": len(rows),
        "total": str(total),
        "lines": [
            {
                "category": str(r.category.value) if hasattr(r.category, "value") else str(r.category),
                "amount": str(r.amount),
                "basis": r.basis,
                "verified": r.verified,
            }
            for r in rows
        ],
        "note": None
        if rows
        else "No damages lines posted. Classify medical bills to build the ledger.",
    }


async def _step_authorities_bundle(db: AsyncSession, matter_id: UUID) -> dict:
    """The issue → authority edges as an ordered bundle for the file."""
    issues = list(
        (
            await db.execute(
                select(LitigationIssue)
                .where(LitigationIssue.matter_id == matter_id)
                .order_by(LitigationIssue.priority, LitigationIssue.title)
            )
        ).scalars().all()
    )
    issue_ids = [i.id for i in issues]
    links = (
        list(
            (
                await db.execute(
                    select(IssueAuthorityLink).where(IssueAuthorityLink.issue_id.in_(issue_ids))
                )
            ).scalars().all()
        )
        if issue_ids
        else []
    )
    by_issue: dict[UUID, list[IssueAuthorityLink]] = {}
    for link in links:
        by_issue.setdefault(link.issue_id, []).append(link)
    bundle = []
    for issue in issues:
        issue_links = by_issue.get(issue.id, [])
        bundle.append(
            {
                "issue": issue.title,
                "issue_code": issue.code,
                "authority_count": len(issue_links),
                "authorities": [
                    {
                        "citation": link.citation,
                        "authority_type": str(link.authority_type),
                        "proposition": link.proposition,
                        "verified": link.verified,
                    }
                    for link in issue_links
                ],
            }
        )
    total = sum(item["authority_count"] for item in bundle)
    return {
        "issue_count": len(bundle),
        "authority_count": total,
        "bundle": bundle,
        "note": None
        if total
        else "No authorities have been linked to this matter's issues yet. Link statute sections or judgments per issue to build the bundle.",
    }


_DETERMINISTIC = {
    "matter_brief": _step_matter_brief,
    "procedural_history": _step_procedural_history,
    "limitation": _step_limitation,
    "upcoming": _step_upcoming,
    "gaps": _step_gaps,
    "standing": _step_standing,
    "latest_orders": _step_latest_orders,
    "pending_applications": _step_pending_applications,
    "authorities_bundle": _step_authorities_bundle,
    "medical_chronology": _step_medical_chronology,
    "medical_gaps": _step_medical_gaps,
    "damages_ledger": _step_damages_ledger,
}


# --- planning mode ---------------------------------------------------------
#
# A PLANNED run has no fixed recipe: the model proposes an ordered list of
# step keys from the catalogue, the executor validates every key against the
# whitelist before running anything, and the run records the plan it executed.


#: Every step key a planned run may name, with what executing it needs.
#: Deterministic keys call _DETERMINISTIC directly; AI keys resolve to the
#: first recipe that defines them, so task type and prompt come from there.
_STEP_CATALOGUE: dict[str, dict] = {
    key: {"kind": "deterministic", "label": label}
    for key, label in [
        ("matter_brief", "Matter and parties"),
        ("procedural_history", "Procedural history"),
        ("limitation", "Limitation position"),
        ("upcoming", "What is due"),
        ("gaps", "Gaps and unresolved contradictions"),
        ("standing", "Where the file stands weakest"),
        ("latest_orders", "Latest court orders"),
        ("pending_applications", "Pending applications"),
        ("authorities_bundle", "Authorities tied to each issue"),
        ("medical_chronology", "Medical chronology"),
        ("medical_gaps", "Missing medical records"),
        ("damages_ledger", "Damages ledger"),
    ]
}
for _spec in RECIPES.values():
    for _step in _spec.steps:
        if _step.key not in _STEP_CATALOGUE:
            _STEP_CATALOGUE[_step.key] = {
                "kind": "ai",
                "label": _step.label,
                "task_type": _step.task_type,
                "query_template": _step.query_template,
                "tools": _step.tools,
            }


STEP_CATALOGUE: list[dict] = [
    {"key": key, "label": info["label"], "kind": info["kind"]}
    for key, info in sorted(_STEP_CATALOGUE.items())
]

#: Public alias for callers (tests, future builder UI) that want the key set.
STEP_CATALOGUE_BY_KEY: dict[str, dict] = _STEP_CATALOGUE


async def validate_plan(plan: list[str] | None) -> list[str]:
    """Checks a proposed step list against the catalogue. Returns the deduped
    plan; raises HTTP 400 with the first unknown key. An empty plan is refused
    outright — a run that executes nothing is a bug, not a choice."""
    if not plan:
        raise HTTPException(status_code=400, detail="A plan must name at least one step")
    cleaned: list[str] = []
    for key in plan:
        if key not in _STEP_CATALOGUE:
            raise HTTPException(status_code=400, detail=f"Unknown step key in plan: {key}")
        if key not in cleaned:
            cleaned.append(key)
    return cleaned


def _render_query(spec: StepSpec, matter, mem) -> str:
    """Fills the step's prompt template from matter memory.

    safe_substitute rather than substitute: a placeholder the recipe author
    forgot to supply should leave the prompt readable, not raise mid-run.
    """
    issues = ", ".join(str(i.get("label", i)) for i in (mem.issues_json or [])) or "none recorded"
    questions = (
        ", ".join(str(q.get("label", q)) for q in (mem.open_questions_json or []))
        or "none recorded"
    )
    contradictions = (
        ", ".join(
            str(c.get("label", "")) for c in (mem.snapshot_json or {}).get("top_contradictions", [])
        )
        or "none recorded"
    )
    return Template(spec.query_template or "").safe_substitute(
        matter_title=matter.title,
        issues=issues,
        open_questions=questions,
        contradictions=contradictions,
        strategy=mem.strategy_notes or "none recorded",
    )


async def propose_plan(
    db: AsyncSession,
    matter_id: UUID,
    goal: str,
    *,
    output_language: str = "en",
    allow_remote: bool = False,
) -> dict:
    """Asks the model for an ordered step list, falling back to a deterministic
    default sequence when no provider is reachable.

    The model's output is treated as a *proposal*: validate_plan still checks
    every key before a run executes anything, and the run records the plan it
    actually ran. A model that invents a step key gets the proposal rejected at
    execution time, never silently dropped.
    """
    matter = await matters_service.get_matter(db, matter_id)
    mem = await memory_service.refresh(db, matter_id)
    catalogue_text = "; ".join(
        f"{item['key']} ({item['label']}, {item['kind']})" for item in STEP_CATALOGUE
    )
    # The plan must be chosen against the actual file, not the goal alone —
    # the model sees the matter title, strategy and open questions so it does
    # not propose steps for issues the file does not raise.
    context_bits = [f"Matter: {matter.title}"]
    if mem.strategy_notes:
        context_bits.append(f"Recorded strategy: {mem.strategy_notes[:400]}")
    if mem.issues_json:
        labels = [str(i.get("label") or i.get("key") or "") for i in mem.issues_json[:8]]
        context_bits.append(f"Issues in play: {', '.join(labels)}")
    if mem.open_questions_json:
        context_bits.append(f"Open questions the file cannot yet answer: {len(mem.open_questions_json)}")
    matter_context = "\n".join(context_bits)
    ai_on = await _ai_available(allow_remote=allow_remote)
    proposed_by = "deterministic-fallback"
    plan: list[str] | None = None
    note = None
    if ai_on:
        try:
            ai_run = await ai_service.run_reasoning(
                db,
                AIReasoningRequest(
                    matter_id=matter_id,
                    task_type=AITaskType.RESEARCH_SYNTHESIS,
                    query=(
                        f"The lawyer's goal for this matter is: {goal}\n\n"
                        f"Matter context:\n{matter_context}\n\n"
                        "Available agent steps (key — label, kind):\n"
                        f"{catalogue_text}\n\n"
                        "Choose an ordered list of step keys, at most 12, that best "
                        "achieves the goal. Reply with ONLY a JSON array of strings, "
                        "e.g. [\"matter_brief\", \"limitation\", \"standing\"]. "
                        "Do not include steps not listed."
                    ),
                    output_language=output_language,
                    allow_remote=allow_remote,
                ),
            )
            text = ai_run.response_text or ""
            # The model is instructed to reply with a bare JSON array; tolerate
            # stray prose around it.
            start, end = text.find("["), text.rfind("]")
            if start != -1 and end > start:
                import json

                parsed = json.loads(text[start : end + 1])
                if isinstance(parsed, list) and all(isinstance(k, str) for k in parsed):
                    plan = parsed
                    proposed_by = ai_run.model_name or "ai"
        except Exception as exc:  # noqa: BLE001 - fall back to the deterministic plan
            note = f"Model planning failed ({type(exc).__name__}); used the default plan."
    if plan is None:
        plan = [
            "matter_brief",
            "latest_orders",
            "pending_applications",
            "limitation",
            "upcoming",
            "gaps",
            "standing",
            "authorities_bundle",
        ]
    validated = await validate_plan(plan)
    return {
        "goal": goal,
        "plan": validated,
        "catalogue": STEP_CATALOGUE,
        "proposed_by": proposed_by,
        "note": note,
    }


async def start_run(
    db: AsyncSession,
    matter_id: UUID,
    recipe: AgentRecipe,
    *,
    output_language: str = "en",
    allow_remote: bool = False,
    plan: list[str] | None = None,
    steps_override: tuple[StepSpec, ...] | None = None,
) -> AgentRun:
    """Runs every step, then stops for review.

    Steps run inline rather than as a background job: the deterministic half is
    a handful of queries, and a lawyer asking for hearing prep is waiting for
    it. Moving to the jobs queue is the right change once AI steps dominate the
    wall time.

    `plan` is required for the PLANNED recipe: the ordered step keys the model
    proposed, validated here against the catalogue before anything runs. It is
    ignored for fixed recipes, which carry their own step order.

    `steps_override` is used by firm-authored workflows: the definition
    compiles to StepSpecs and passes them here, so the executor's guarantees
    (deterministic-first, AI skipped not failed, stop at the lawyer) hold for
    workflow runs unchanged.
    """
    matter = await matters_service.get_matter(db, matter_id)
    if recipe is AgentRecipe.PLANNED:
        validated_plan = await validate_plan(plan)
        spec = RecipeSpec(
            recipe=AgentRecipe.PLANNED,
            title="Planned matter work",
            description="Steps proposed by the model and validated before execution.",
            steps=tuple(
                StepSpec(
                    key=key,
                    label=_STEP_CATALOGUE[key]["label"],
                    kind=AgentStepKind.DETERMINISTIC
                    if _STEP_CATALOGUE[key]["kind"] == "deterministic"
                    else AgentStepKind.AI,
                    task_type=_STEP_CATALOGUE[key].get("task_type"),
                    query_template=_STEP_CATALOGUE[key].get("query_template"),
                    tools=_STEP_CATALOGUE[key].get("tools") or (),
                )
                for key in validated_plan
            ),
        )
    elif steps_override is not None:
        spec = RecipeSpec(
            recipe=recipe,
            title=recipe.value.replace("_", " ").title(),
            description="Firm-authored workflow definition.",
            steps=steps_override,
        )
    else:
        spec: RecipeSpec = get_recipe(recipe)
    ai_on = await _ai_available(allow_remote=allow_remote)
    # Two different reasons a step can be skipped, and a lawyer needs to know
    # which: nothing to call, or something to call that this run declined to
    # reach. Computed once — it cannot change mid-run.
    provider_status = await ai_service.provider_status()
    if not (provider_status.get("local_enabled") or provider_status.get("remote_enabled")):
        skip_note = (
            "No AI provider is configured, so this step did not run. "
            "The deterministic steps are unaffected."
        )
    else:
        skip_note = (
            "A hosted model is configured but this run did not opt in to sending "
            "matter content to it, so this step did not run. The deterministic "
            "steps are unaffected."
        )

    run = AgentRun(
        matter_id=matter_id,
        recipe=recipe,
        title=spec.title,
        status=AgentRunStatus.RUNNING,
        output_language=output_language,
        ai_available=ai_on,
        plan_json=plan if recipe is AgentRecipe.PLANNED else [],
    )
    db.add(run)
    await db.flush()

    mem = await memory_service.refresh(db, matter_id)

    for ordinal, step_spec in enumerate(spec.steps):
        step = AgentStep(
            run_id=run.id,
            ordinal=ordinal,
            step_key=step_spec.key,
            label=step_spec.label,
            kind=step_spec.kind,
            status=AgentStepStatus.PENDING,
        )
        db.add(step)
        await db.flush()

        try:
            if step_spec.kind is AgentStepKind.DETERMINISTIC:
                handler = _DETERMINISTIC[step_spec.key]
                step.output_json = await handler(db, matter_id)
                step.status = AgentStepStatus.COMPLETED
            elif not ai_on:
                step.status = AgentStepStatus.SKIPPED
                step.note = skip_note
            else:
                ai_run = await ai_service.run_reasoning(
                    db,
                    AIReasoningRequest(
                        matter_id=matter_id,
                        task_type=step_spec.task_type,
                        query=_render_query(step_spec, matter, mem),
                        output_language=output_language,
                        allow_remote=allow_remote,
                    ),
                    tools=resolve_tools(step_spec.tools),
                )
                step.ai_run_id = ai_run.id
                step.output_json = {
                    "response_text": ai_run.response_text,
                    "verification_status": str(ai_run.verification_status),
                    "review_status": str(ai_run.review_status),
                }
                step.status = AgentStepStatus.COMPLETED
        except HTTPException as exc:
            # A missing prerequisite is the step's problem, not the run's: the
            # rest of the report is still worth having.
            step.status = AgentStepStatus.FAILED
            step.error_message = str(exc.detail)
        except Exception as exc:  # noqa: BLE001 - recorded on the step, run continues
            step.status = AgentStepStatus.FAILED
            step.error_message = f"{type(exc).__name__}: {exc}"

        step.completed_at = datetime.now(UTC)
        await db.flush()

    await db.refresh(run)
    run.summary_json = _summarize(run)
    run.status = AgentRunStatus.AWAITING_APPROVAL
    run.completed_at = datetime.now(UTC)
    # One commit for the whole run: a half-written report is worse than none,
    # and the steps are fast enough that holding the transaction is cheap.
    await db.commit()
    await db.refresh(run)
    return run


def _summarize(run: AgentRun) -> dict:
    by_key = {step.step_key: step for step in run.steps}
    limitation = by_key.get("limitation")
    gaps = by_key.get("gaps")
    upcoming = by_key.get("upcoming")
    return {
        "steps_total": len(run.steps),
        "steps_completed": sum(1 for s in run.steps if s.status is AgentStepStatus.COMPLETED),
        "steps_skipped": sum(1 for s in run.steps if s.status is AgentStepStatus.SKIPPED),
        "steps_failed": sum(1 for s in run.steps if s.status is AgentStepStatus.FAILED),
        "expired_deadlines": (limitation.output_json or {}).get("expired_count", 0)
        if limitation
        else 0,
        "unresolved_contradictions": (gaps.output_json or {}).get(
            "unresolved_contradiction_count", 0
        )
        if gaps
        else 0,
        "due_in_14_days": (upcoming.output_json or {}).get("item_count", 0) if upcoming else 0,
    }


async def get_run(db: AsyncSession, run_id: UUID) -> AgentRun:
    run = await db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return run


async def list_runs(db: AsyncSession, *, matter_id: UUID | None = None, limit: int = 50):
    stmt = select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)
    if matter_id is not None:
        stmt = stmt.where(AgentRun.matter_id == matter_id)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def review_run(
    db: AsyncSession,
    run_id: UUID,
    *,
    approved: bool,
    notes: str | None,
    reviewer: str | None,
) -> AgentRun:
    run = await get_run(db, run_id)
    if run.status is AgentRunStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Run has not finished")
    if run.status is AgentRunStatus.FAILED:
        raise HTTPException(status_code=409, detail="Run failed and cannot be approved")
    run.status = AgentRunStatus.APPROVED if approved else AgentRunStatus.REJECTED
    run.review_notes = notes
    run.reviewed_by = reviewer
    run.reviewed_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(run)
    return run


def list_recipes() -> list[dict]:
    return [
        {
            "recipe": spec.recipe,
            "title": spec.title,
            "description": spec.description,
            "step_count": len(spec.steps),
            "deterministic_step_count": spec.deterministic_step_count,
        }
        for spec in RECIPES.values()
    ]
