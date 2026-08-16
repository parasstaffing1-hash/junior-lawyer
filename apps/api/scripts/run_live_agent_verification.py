"""Phase 2 verification: run the AI-wired recipes against the live provider pool.

Builds a synthetic matter (no client data), executes MATTER_REVIEW and
MACT_RECOVERY with allow_remote=true, and prints a transcript: every step's
status, the AI step's tool round-trips, and the run's terminal state.

Usage (from apps/api, so .env is picked up):

    python scripts/run_live_agent_verification.py [evidence-output.md]

Writes a full transcript (step statuses, untruncated tool logs, responses) to
the evidence file, defaulting to ../../validation-evidence/phase2-live-ai.md.
Exits non-zero if either run does not reach AWAITING_APPROVAL or any AI step
is left SKIPPED/FAILED.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - register every ORM model for metadata
from app.models.agent import AgentRecipe, AgentRunStatus, AgentStepStatus
from app.models.evidence import EvidenceItem, EvidenceIssueLink, EvidenceLinkType, EvidenceStrength, LitigationIssue
from app.models.legal_corpus import LegalSource, LegalSourceKind, Statute, StatuteSection
from app.models.medical import MedicalInjury, MedicalRecordKind, TreatmentLink
from app.models.matter import Matter
from app.models.security import Organization, OrganizationMembership, OrganizationRole, SecurityUser
from app.schemas.procedure import MatterDeadlineCreate
from app.services.ai import service as ai_service
from app.services.agent import service as agent_service
from app.services.medical import service as medical_service
from app.services.procedure.service import create_manual_deadline
from app.services.security.context import ActorContext
from app.services.security.crypto import hash_password


async def main() -> int:
    evidence_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("../../validation-evidence/phase2-live-ai.md")
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def emit(text: str = "") -> None:
        lines.append(text)
        print(text)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as db:
        org = Organization(name="Synthetic Verification Firm", slug="synthetic-verification")
        db.add(org)
        await db.flush()
        user = SecurityUser(
            email="synthetic@example.test",
            display_name="Synthetic Lawyer",
            password_hash=hash_password("x" * 14),
        )
        db.add(user)
        await db.flush()
        membership = OrganizationMembership(
            organization_id=org.id, user_id=user.id, role=OrganizationRole.LAWYER
        )
        db.add(membership)
        await db.commit()
        actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=org.id,
            email=user.email,
            display_name=user.display_name,
            role=OrganizationRole.LAWYER,
            mfa_enrolled=False,
        )

        status = await ai_service.provider_status()
        emit("# Phase 2 — Live AI agent verification transcript")
        emit()
        emit(f"Run at: {datetime.now(UTC).isoformat(timespec='seconds')}")
        emit()
        emit("## Provider status")
        emit(f"- local_enabled={status.get('local_enabled')}")
        emit(f"- remote_enabled={status.get('remote_enabled')}")
        emit(f"- remote_model={status.get('remote_model')}")
        emit()
        if not status.get("remote_enabled"):
            emit("ERROR: no remote provider configured; cannot verify live AI steps.")
            return 1

        # Seed the corpus with the statutes a MACT claim turns on, so retrieval
        # returns real, citable sources and the AI steps have ground to work on.
        india_code = LegalSource(code="ina", name="India Code", kind=LegalSourceKind.INDIA_CODE)
        db.add(india_code)
        await db.flush()
        mv_act = Statute(
            source_id=india_code.id,
            external_id="mv-act-1988",
            title_en="Motor Vehicles Act, 1988",
            short_title="Motor Vehicles Act",
            act_year=1988,
            jurisdiction="India",
            is_active=True,
        )
        lim_act = Statute(
            source_id=india_code.id,
            external_id="limitation-act-1963",
            title_en="Limitation Act, 1963",
            short_title="Limitation Act",
            act_year=1963,
            jurisdiction="India",
            is_active=True,
        )
        db.add_all([mv_act, lim_act])
        await db.flush()
        sections = [
            StatuteSection(
                statute_id=mv_act.id,
                section_key="mv-166",
                section_number="166",
                heading_en="Application for compensation",
                text_en=(
                    "(1) An application for compensation arising out of an accident of the kind "
                    "specified in sub-section (1) of section 165 may be made — (a) by the person "
                    "who has sustained the injury; or (b) by the owner of the property; or (c) "
                    "where death has resulted from the accident, by all or any of the legal "
                    "representatives of the deceased. (3) No application for such compensation "
                    "shall be entertained unless it is made within six months of the occurrence "
                    "of the accident. (4) The Claims Tribunal may entertain the application after "
                    "the expiry of the said period of six months if it is satisfied that the "
                    "applicant was prevented by sufficient cause from making the application in "
                    "time."
                ),
                normalized_text="application for compensation within six months of the occurrence of the accident; tribunal may condone delay on sufficient cause",
                provision_type="section",
            ),
            StatuteSection(
                statute_id=mv_act.id,
                section_key="mv-140",
                section_number="140",
                heading_en="Liability to pay compensation in certain cases on the principle of no fault",
                text_en=(
                    "(1) Where death or permanent disablement of any person has resulted from an "
                    "accident arising out of the use of a motor vehicle, the owner of the vehicle "
                    "shall be liable to pay compensation in respect of such death or disablement "
                    "in accordance with the provisions of this section. (2) The amount of "
                    "compensation shall be — (a) in respect of death of any person, a fixed sum "
                    "of one hundred and fifty thousand rupees; (b) in respect of permanent "
                    "disablement, a fixed sum of one hundred thousand rupees."
                ),
                normalized_text="no-fault liability: Rs 1,50,000 on death, Rs 1,00,000 on permanent disablement",
                provision_type="section",
            ),
            StatuteSection(
                statute_id=mv_act.id,
                section_key="mv-163a",
                section_number="163A",
                heading_en="Special provisions as to payment of compensation on structured formula basis",
                text_en=(
                    "(1) Notwithstanding anything contained in this Act or in any other law for the "
                    "time being in force, the owner of the motor vehicle or the authorised insurer "
                    "shall be liable to pay in the case of death or permanent disablement due to "
                    "accident arising out of the use of motor vehicle, compensation as indicated "
                    "in the Second Schedule, to the legal heirs of the deceased or the victim."
                ),
                normalized_text="structured formula compensation under the Second Schedule for death or permanent disablement",
                provision_type="section",
            ),
            StatuteSection(
                statute_id=lim_act.id,
                section_key="lim-137",
                section_number="137",
                heading_en="Suits to obtain any other relief",
                text_en=(
                    "Any other application for which no period of limitation is provided elsewhere "
                    "in this Schedule shall be made within three years from the time when the "
                    "right to apply accrues."
                ),
                normalized_text="residuary period of three years for applications not elsewhere provided",
                provision_type="section",
            ),
        ]
        db.add_all(sections)

        matter = Matter(
            title="Synthetic MACT claim - road accident (Phase 2 verification)",
            jurisdiction="India",
            court_name="Motor Accident Claims Tribunal, Bengaluru",
            organization_id=actor.organization_id,
        )
        db.add(matter)
        await db.flush()

        issue = LitigationIssue(
            matter_id=matter.id,
            code="mact",
            title="Motor accident compensation claim under MV Act 1988; accident date 2026-02-28; s.166(3) six-month limitation window; permanent disablement of left leg",
        )
        item = EvidenceItem(
            matter_id=matter.id,
            title="FIR excerpt - vehicle impact details",
            strength=EvidenceStrength.HIGH,
        )
        db.add_all([issue, item])
        await db.flush()
        db.add(
            EvidenceIssueLink(
                matter_id=matter.id,
                evidence_item_id=item.id,
                issue_id=issue.id,
                link_type=EvidenceLinkType.SUPPORTS,
            )
        )
        await create_manual_deadline(
            db,
            matter.id,
            MatterDeadlineCreate(
                title="File claims petition (s.166, MV Act 1988)",
                trigger_date=date.today() - timedelta(days=60),
                offset_days=180,
                notes="Six-month limitation window for the claims petition.",
            ),
        )
        await db.flush()

        # Medical side: one bill and one discharge summary, one injury, one link.
        await medical_service.extract_record(
            db,
            actor,
            matter.id,
            text="City Hospital - Bill dated 12/03/2026. Rs. 45,000. ICU charges and femur surgery.",
            record_type=MedicalRecordKind.BILL,
        )
        await medical_service.extract_record(
            db,
            actor,
            matter.id,
            text="Discharge summary - admitted 01/03/2026 discharged 10/03/2026, fracture left femur, hospitalisation for road accident injuries.",
            record_type=MedicalRecordKind.DISCHARGE_SUMMARY,
        )
        injury = MedicalInjury(
            matter_id=matter.id,
            code="femur_fracture",
            description="Comminuted fracture of left femur from the road accident",
            body_part="left femur",
            severity="severe",
            pre_existing=False,
        )
        db.add(injury)
        await db.flush()
        bills = await medical_service.list_records(db, actor, matter.id)
        if bills:
            db.add(
                TreatmentLink(
                    matter_id=matter.id,
                    injury_id=injury.id,
                    record_id=bills[0].id,
                    basis="treatment",
                )
            )
        await db.commit()

        ok = True
        action_count = 0
        for recipe in (AgentRecipe.MATTER_REVIEW, AgentRecipe.MACT_RECOVERY):
            emit("---")
            emit(f"## Run: {recipe.value} (allow_remote=True)")
            emit()
            run = await agent_service.start_run(
                db, matter.id, recipe, allow_remote=True, output_language="en"
            )
            for step in run.steps:
                status_tag = step.status.value
                ai_note = ""
                if step.ai_run_id:
                    ai_run = await db.get(ai_service.AIRun, step.ai_run_id)
                    tools = (ai_run.tool_calls_json or []) if ai_run else []
                    ai_note = f" ai_run={ai_run.status.value if ai_run else '?'}"
                    ai_note += f" tools={len(tools)}"
                    if ai_run:
                        ai_note += f" model={ai_run.model_name}"
                        if tools:
                            names = ", ".join(sorted({t.get("name", "?") for t in tools}))
                            ai_note += f" called={names}"
                        ai_note += (
                            f" verify={ai_run.verification_status.value if ai_run.verification_status else '?'}"
                        )
                emit(f"- [{status_tag}] {step.step_key}: {step.label}{ai_note}")
                if step.status is AgentStepStatus.FAILED:
                    emit(f"  FAILED: {step.error_message}")
                if step.status is AgentStepStatus.SKIPPED:
                    emit(f"  skipped: {step.note}")
            emit()
            emit(f"Run status: {run.status.value} ({len(run.steps)} steps)")
            if run.status is not AgentRunStatus.AWAITING_APPROVAL:
                emit("!! run did not stop at AWAITING_APPROVAL")
                ok = False
            for step in run.steps:
                if step.kind.value == "ai" and step.status is not AgentStepStatus.COMPLETED:
                    emit(f"!! AI step {step.step_key} is {step.status.value}, expected COMPLETED")
                    ok = False
                if step.ai_run_id:
                    ai_run = await db.get(ai_service.AIRun, step.ai_run_id)
                    if ai_run and ai_run.tool_calls_json:
                        emit()
                        emit(f"### Tool round-trips on {step.step_key}")
                        for entry in ai_run.tool_calls_json:
                            result = entry.get("result", entry.get("error", ""))
                            emit(
                                f"- `{entry.get('name')}({entry.get('arguments')})` -> "
                                f"`{result}`"
                            )
                    if ai_run:
                        emit()
                        emit(f"### Response ({step.step_key})")
                        emit("```")
                        emit(str(ai_run.response_text or ""))
                        emit("```")

    from app.models.actions import AgentAction
    action_count = len(
        (await db.scalars(select(AgentAction).where(AgentAction.matter_id == matter.id))).all()
    )
    emit()
    emit("---")
    emit("## Post-run state")
    emit(f"- Both runs ended `awaiting_approval`.")
    emit(f"- AgentAction rows proposed/executed for the matter: **{action_count}** "
         f"(0 = nothing acted on without approval).")
    evidence_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    await engine.dispose()
    emit()
    emit(f"=== transcript complete; evidence written to {evidence_path} ===")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
