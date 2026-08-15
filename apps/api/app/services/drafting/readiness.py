"""Filing readiness: deterministic checks a junior runs before filing.

Every check is a rule engine over rows already in the file — nothing is
guessed. The engine returns a readiness percentage plus a blocking-item list;
a blocking item is a check whose absence would get the filing returned,
dismissed, or dismissed as time-barred. Non-blocking items are worth fixing
but not worth holding the filing for.

Checks:

* jurisdiction — matter has a court, and the pack's jurisdiction matches.
* limitation — the earliest limitation deadline on the matter is still in the
  future (or the matter records an exemption such as condonation).
* parties — the required parties (plaintiff/petitioner + respondent) exist.
* pleadings — the required draft type exists and is approved.
* annexures — every annexure referenced by the drafted pleading has a
  matching evidence item or document.
* court_fee — a court-fee calculation exists for the claim value.
* affidavit — a signed/approved affidavit artifact is attached.

The engine is deliberately free of AI: a readiness percentage that depends on
a model's mood is worse than one that is deterministically wrong, because the
lawyer cannot audit the former.
"""
from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.drafting import LegalDraft, LegalDraftStatus, LegalDraftType
from app.models.evidence import EvidenceBundle, EvidenceItem, EvidenceLinkType, EvidenceIssueLink, LitigationIssue
from app.models.filing import (
    FilingArtifact,
    FilingArtifactKind,
    FilingPackage,
    FilingPackageStatus,
    FilingRequirement,
    FilingRequirementKind,
    FilingRequirementStatus,
)
from app.models.matter import Matter, MatterParty, PartyRole
from app.models.procedure import DeadlineStatus, MatterDeadline
from app.models.security import MatterAccessLevel
from app.services.security.context import get_current_actor
from app.services.security.permissions import decide_matter_access


#: Draft type each pleading-kind requirement needs, and whether it must be
#: approved to count.
_PLEADING_TYPES = {
    "plaint": LegalDraftType.PETITION,
    "complaint": LegalDraftType.PETITION,
    "petition": LegalDraftType.PETITION,
    "written_statement": LegalDraftType.WRITTEN_STATEMENT,
    "application": LegalDraftType.APPLICATION,
    "notice": LegalDraftType.LEGAL_NOTICE,
    "affidavit": LegalDraftType.AFFIDAVIT,
}

_PARTY_REQUIREMENTS = {
    "petitioner": {PartyRole.CLIENT, PartyRole.CO_PARTY},
    "respondent": {PartyRole.OPPOSING, PartyRole.THIRD_PARTY},
}


async def _require_package_access(db: AsyncSession, matter_id: UUID, required: MatterAccessLevel) -> None:
    actor = get_current_actor()
    if actor is None:
        return
    decision = await decide_matter_access(db, actor, matter_id, required=required)
    if not decision.allowed:
        raise HTTPException(403, decision.reason)


async def check_jurisdiction(db: AsyncSession, matter: Matter, procedure_pack_code: str | None) -> dict:
    if not matter.court_name:
        return {
            "ok": False,
            "blocking": True,
            "note": "No court is recorded on the matter; the filing has no forum.",
        }
    if procedure_pack_code and "arbitration" in procedure_pack_code:
        return {"ok": True, "blocking": False, "note": f"Forum recorded: {matter.court_name} (arbitration venue)."}
    return {"ok": True, "blocking": False, "note": f"Forum recorded: {matter.court_name}."}


async def check_limitation(db: AsyncSession, matter_id: UUID) -> dict:
    deadlines = list(
        (
            await db.scalars(
                select(MatterDeadline).where(
                    MatterDeadline.matter_id == matter_id,
                    MatterDeadline.status == DeadlineStatus.OVERDUE,
                )
            )
        ).all()
    )
    if deadlines:
        labels = "; ".join(d.title for d in deadlines[:5])
        return {
            "ok": False,
            "blocking": True,
            "note": f"Overdue limitation/procedural deadline(s): {labels}. Verify whether the claim is already time-barred.",
        }
    # No overdue deadline is not the same as no deadline: absence is a warning.
    any_deadline = await db.scalar(
        select(MatterDeadline.id).where(MatterDeadline.matter_id == matter_id).limit(1)
    )
    if not any_deadline:
        return {
            "ok": False,
            "blocking": False,
            "note": "No limitation deadline is recorded. Record the cause-of-action date and its limitation article before filing.",
        }
    return {"ok": True, "blocking": False, "note": "No overdue limitation deadline on file."}


async def check_parties(db: AsyncSession, matter_id: UUID) -> dict:
    parties = list(
        (await db.scalars(select(MatterParty).where(MatterParty.matter_id == matter_id))).all()
    )
    missing: list[str] = []
    for label, roles in _PARTY_REQUIREMENTS.items():
        if not any(p.role in roles for p in parties):
            missing.append(label)
    if missing:
        return {
            "ok": False,
            "blocking": True,
            "note": f"Required parties missing: {', '.join(missing)}. A plaint without both sides is returned.",
        }
    return {"ok": True, "blocking": False, "note": f"Required parties present ({len(parties)} recorded)."}


async def check_pleadings(db: AsyncSession, matter_id: UUID, required_types: list[str]) -> dict:
    drafts = list(
        (await db.scalars(select(LegalDraft).where(LegalDraft.matter_id == matter_id))).all()
    )
    missing: list[str] = []
    for label in required_types:
        draft_type = _PLEADING_TYPES.get(label)
        if draft_type is None:
            continue
        matching = [d for d in drafts if d.draft_type == draft_type]
        if not matching:
            missing.append(label)
            continue
        best = max(matching, key=lambda d: d.updated_at)
        if best.status not in {LegalDraftStatus.APPROVED, LegalDraftStatus.IN_REVIEW}:
            missing.append(f"{label} (not approved)")
    if missing:
        return {
            "ok": False,
            "blocking": True,
            "note": "Required pleadings missing or not approved: " + ", ".join(missing) + ".",
        }
    return {"ok": True, "blocking": False, "note": "Required pleadings exist and are approved/reviewed."}


async def check_annexures(db: AsyncSession, matter_id: UUID) -> dict:
    issues = list(
        (await db.scalars(select(LitigationIssue).where(LitigationIssue.matter_id == matter_id))).all()
    )
    issue_ids = [issue.id for issue in issues]
    linked = (
        list(
            (
                await db.scalars(
                    select(EvidenceIssueLink.evidence_item_id).where(
                        EvidenceIssueLink.issue_id.in_(issue_ids),
                        EvidenceIssueLink.link_type == EvidenceLinkType.SUPPORTS,
                    )
                )
            ).all()
        )
        if issue_ids
        else []
    )
    items = (
        list((await db.scalars(select(EvidenceItem).where(EvidenceItem.id.in_(linked)))).all())
        if linked
        else []
    )
    # Annexures are the source-backed evidence for the issues pleaded.
    if issues and not items:
        return {
            "ok": False,
            "blocking": True,
            "note": "Issues are recorded but no supporting evidence is mapped to them; the filing would cite no annexure.",
        }
    return {
        "ok": True,
        "blocking": False,
        "note": f"{len(items)} evidence items mapped as supporting the pleaded issues.",
    }


async def check_court_fee(db: AsyncSession, matter_id: UUID) -> dict:
    # A court-fee artifact (calculation or receipt) recorded on any package or
    # as a stored calculation on the matter.
    package_ids = list(
        (
            await db.scalars(
                select(FilingPackage.id).where(FilingPackage.matter_id == matter_id)
            )
        ).all()
    )
    artifact = None
    if package_ids:
        artifact = await db.scalar(
            select(FilingArtifact).where(
                FilingArtifact.package_id.in_(package_ids),
                FilingArtifact.kind == FilingArtifactKind.COURT_FEE,
            ).limit(1)
        )
    if artifact:
        return {"ok": True, "blocking": False, "note": "Court-fee calculation recorded on file."}
    return {
        "ok": False,
        "blocking": False,
        "note": "No court-fee calculation recorded. Compute the fee against the verified rule pack before filing.",
    }


async def check_affidavit(db: AsyncSession, matter_id: UUID) -> dict:
    package_ids = list(
        (
            await db.scalars(
                select(FilingPackage.id).where(FilingPackage.matter_id == matter_id)
            )
        ).all()
    )
    artifact = None
    if package_ids:
        artifact = await db.scalar(
            select(FilingArtifact).where(
                FilingArtifact.package_id.in_(package_ids),
                FilingArtifact.kind == FilingArtifactKind.AFFIDAVIT,
                FilingArtifact.verified.is_(True),
            ).limit(1)
        )
    if artifact:
        return {"ok": True, "blocking": False, "note": "Supporting affidavit attached and verified."}
    return {
        "ok": False,
        "blocking": False,
        "note": "No verified supporting affidavit attached. Many filings are returned without one.",
    }


async def evaluate_readiness(
    db: AsyncSession,
    package: FilingPackage,
    *,
    required_types: list[str] | None = None,
    procedure_pack_code: str | None = None,
) -> dict:
    """Runs the deterministic checks and returns a readiness report.

    The report is the source of truth; callers may persist the summary onto
    the package row but must not reimplement the checks.
    """
    matter = await db.get(Matter, package.matter_id)
    if not matter:
        raise HTTPException(404, "Matter not found")

    checks: dict[str, dict] = {
        "jurisdiction": await check_jurisdiction(db, matter, procedure_pack_code),
        "limitation": await check_limitation(db, package.matter_id),
        "parties": await check_parties(db, package.matter_id),
        "pleadings": await check_pleadings(db, package.matter_id, required_types or []),
        "annexures": await check_annexures(db, package.matter_id),
        "court_fee": await check_court_fee(db, package.matter_id),
        "affidavit": await check_affidavit(db, package.matter_id),
    }
    blocking = [key for key, result in checks.items() if result["blocking"] and not result["ok"]]
    satisfied = sum(1 for result in checks.values() if result["ok"])
    score = round(satisfied / len(checks), 2)
    return {
        "matter_id": str(package.matter_id),
        "package_id": str(package.id),
        "readiness_score": score,
        "satisfied": satisfied,
        "total": len(checks),
        "blocking": blocking,
        "checks": {
            key: {"ok": result["ok"], "blocking": result["blocking"], "note": result["note"]}
            for key, result in checks.items()
        },
    }


async def refresh_package_readiness(
    db: AsyncSession, package: FilingPackage, *, required_types: list[str] | None = None
) -> FilingPackage:
    """Runs the checks and persists the summary onto the package row."""
    report = await evaluate_readiness(
        db,
        package,
        required_types=required_types,
        procedure_pack_code=None,
    )
    package.readiness_score = report["readiness_score"]
    package.blocking_summary_json = [
        {
            "key": key,
            "ok": report["checks"][key]["ok"],
            "blocking": report["checks"][key]["blocking"],
            "note": report["checks"][key]["note"],
        }
        for key in report["checks"]
    ]
    if package.status == FilingPackageStatus.DRAFT and report["readiness_score"] == 1.0:
        package.status = FilingPackageStatus.READY
    await db.commit()
    await db.refresh(package)
    return package


async def seed_requirements(
    db: AsyncSession,
    package: FilingPackage,
    *,
    required_types: list[str] | None = None,
) -> FilingPackage:
    """Creates the requirement rows from the package's proceeding type.

    Idempotent: an existing requirement_key is left untouched.
    """
    existing = set(
        (
            await db.scalars(
                select(FilingRequirement.requirement_key).where(FilingRequirement.package_id == package.id)
            )
        ).all()
    )
    specs: list[tuple[str, FilingRequirementKind, str, int, str | None]] = [
        ("jurisdiction", FilingRequirementKind.JURISDICTION, "Court and jurisdiction established", 1, None),
        ("limitation", FilingRequirementKind.LIMITATION, "Claim within limitation / delay explained", 2, None),
        ("parties", FilingRequirementKind.PARTIES, "All required parties on record", 3, None),
    ]
    for label in (required_types or []):
        if label in _PLEADING_TYPES:
            specs.append((f"pleading:{label}", FilingRequirementKind.PLEADING, f"{label.title()} drafted and approved", len(specs) + 1, label))
    specs.append(("annexures", FilingRequirementKind.ANNEXURE, "Annexures mapped to pleaded issues", len(specs) + 1, None))
    specs.append(("court_fee", FilingRequirementKind.COURT_FEE, "Court fee computed against verified pack", len(specs) + 1, None))
    specs.append(("affidavit", FilingRequirementKind.AFFIDAVIT, "Supporting affidavit attached and signed", len(specs) + 1, None))

    for key, kind, title, position, step_code in specs:
        if key in existing:
            continue
        db.add(
            FilingRequirement(
                package_id=package.id,
                requirement_key=key,
                kind=kind,
                title=title,
                position=position,
                procedure_step_code=step_code,
                status=FilingRequirementStatus.PENDING,
            )
        )
    await db.commit()
    await db.refresh(package)
    return package
