"""Filing package service: create packages, seed requirements, run readiness,
assemble the filing bundle and export it.

Assembly produces the physical packet a junior assembles before filing: the
index, the list of dates, the memo of parties, the vakalatnama checklist, the
court-fee endorsement, and the annexure bundle. Everything is drawn from rows
already in the file; nothing is invented at assembly time.
"""
from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.document import Document
from app.models.drafting import LegalDraft
from app.models.evidence import (
    EvidenceBundle,
    EvidenceBundleItem,
    EvidenceItem,
    EvidenceLinkType,
    EvidenceIssueLink,
    LitigationIssue,
)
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
from app.models.procedure import Hearing, MatterDeadline
from app.models.security import MatterAccessLevel
from app.schemas.filing import (
    FilingArtifactCreate,
    FilingPackageCreate,
    FilingPackageUpdate,
)
from app.services.drafting.readiness import evaluate_readiness, refresh_package_readiness, seed_requirements
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access


#: Which artifact kinds can satisfy each requirement kind. A requirement is
#: only marked SATISFIED when the attached artifact is one of these; anything
#: else stays pending so the file never claims readiness it does not have.
_REQUIREMENT_SATISFYING_KINDS: dict[FilingRequirementKind, frozenset[FilingArtifactKind]] = {
    FilingRequirementKind.PLEADING: frozenset({FilingArtifactKind.LEGAL_DRAFT}),
    FilingRequirementKind.APPLICATION: frozenset({FilingArtifactKind.LEGAL_DRAFT}),
    FilingRequirementKind.AFFIDAVIT: frozenset({FilingArtifactKind.AFFIDAVIT}),
    FilingRequirementKind.COURT_FEE: frozenset({FilingArtifactKind.COURT_FEE}),
    FilingRequirementKind.ANNEXURE: frozenset({FilingArtifactKind.DOCUMENT, FilingArtifactKind.EVIDENCE_BUNDLE}),
    FilingRequirementKind.JURISDICTION: frozenset({FilingArtifactKind.DOCUMENT, FilingArtifactKind.CALCULATION}),
    FilingRequirementKind.LIMITATION: frozenset({FilingArtifactKind.DOCUMENT, FilingArtifactKind.CALCULATION}),
    FilingRequirementKind.PARTIES: frozenset({FilingArtifactKind.DOCUMENT}),
    FilingRequirementKind.OTHER: frozenset({FilingArtifactKind.DOCUMENT, FilingArtifactKind.OTHER}),
}


def _satisfying_kinds(requirement_kind: FilingRequirementKind) -> frozenset[FilingArtifactKind]:
    return _REQUIREMENT_SATISFYING_KINDS.get(requirement_kind, frozenset())


def _package_options():
    return (
        selectinload(FilingPackage.requirements),
        selectinload(FilingPackage.artifacts),
    )


async def _access(db: AsyncSession, actor: ActorContext, matter_id: UUID, required: MatterAccessLevel) -> None:
    decision = await decide_matter_access(db, actor, matter_id, required=required)
    if not decision.allowed:
        raise HTTPException(403, decision.reason)


async def create_package(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    payload: FilingPackageCreate,
) -> FilingPackage:
    await _access(db, actor, matter_id, MatterAccessLevel.WORK)
    matter = await db.get(Matter, matter_id)
    if not matter:
        raise HTTPException(404, "Matter not found")
    package = FilingPackage(
        matter_id=matter_id,
        procedure_pack_id=payload.procedure_pack_id,
        title=payload.title,
        proceeding_type=payload.proceeding_type,
        status=FilingPackageStatus.DRAFT,
        created_by_user_id=actor.user_id,
        notes=payload.notes,
        metadata_json={
            "required_pleadings": payload.required_pleadings,
            "court_name": matter.court_name,
            "case_number": matter.case_number,
        },
    )
    db.add(package)
    await db.flush()
    await seed_requirements(db, package, required_types=payload.required_pleadings)
    await refresh_package_readiness(db, package, required_types=payload.required_pleadings)
    return await get_package(db, actor, package.id)


async def get_package(db: AsyncSession, actor: ActorContext, package_id: UUID) -> FilingPackage:
    package = await db.scalar(
        select(FilingPackage).where(FilingPackage.id == package_id).options(*_package_options())
    )
    if not package:
        raise HTTPException(404, "Filing package not found")
    await _access(db, actor, package.matter_id, MatterAccessLevel.VIEW)
    return package


async def list_packages(
    db: AsyncSession, actor: ActorContext, matter_id: UUID
) -> list[FilingPackage]:
    await _access(db, actor, matter_id, MatterAccessLevel.VIEW)
    return list(
        (
            await db.scalars(
                select(FilingPackage)
                .where(FilingPackage.matter_id == matter_id)
                .order_by(FilingPackage.updated_at.desc())
                .options(*_package_options())
            )
        ).all()
    )


async def update_package(
    db: AsyncSession,
    actor: ActorContext,
    package_id: UUID,
    payload: FilingPackageUpdate,
) -> FilingPackage:
    package = await get_package(db, actor, package_id)
    await _access(db, actor, package.matter_id, MatterAccessLevel.WORK)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(package, key, value)
    await db.commit()
    return await get_package(db, actor, package_id)


async def rerun_readiness(db: AsyncSession, actor: ActorContext, package_id: UUID) -> dict:
    package = await get_package(db, actor, package_id)
    await _access(db, actor, package.matter_id, MatterAccessLevel.WORK)
    required = (package.metadata_json or {}).get("required_pleadings", [])
    report = await evaluate_readiness(db, package, required_types=required)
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
    return report


async def add_artifact(
    db: AsyncSession,
    actor: ActorContext,
    package_id: UUID,
    payload: FilingArtifactCreate,
) -> FilingArtifact:
    package = await get_package(db, actor, package_id)
    await _access(db, actor, package.matter_id, MatterAccessLevel.WORK)
    requirement = await db.get(FilingRequirement, payload.requirement_id)
    if not requirement or requirement.package_id != package.id:
        raise HTTPException(404, "Requirement not found on this package")
    existing = await db.scalar(
        select(FilingArtifact).where(
            FilingArtifact.requirement_id == requirement.id,
            FilingArtifact.artifact_key == payload.artifact_key,
        )
    )
    if existing:
        raise HTTPException(409, f"Artifact already exists: {payload.artifact_key}")
    source_label = payload.source_label
    if payload.source_id and not source_label:
        source_label = await _resolve_source_label(db, payload.source_type, payload.source_id)
    artifact = FilingArtifact(
        requirement_id=requirement.id,
        package_id=package.id,
        artifact_key=payload.artifact_key,
        kind=payload.kind,
        title=payload.title,
        source_type=payload.source_type,
        source_id=payload.source_id,
        source_label=source_label,
        verified=payload.verified,
    )
    db.add(artifact)
    await db.flush()
    if artifact.kind in _satisfying_kinds(requirement.kind):
        requirement.status = FilingRequirementStatus.SATISFIED
        requirement.evidence_note = f"Satisfied by artifact: {artifact.title}"
    else:
        # A mismatched artifact is attached but does not satisfy the
        # requirement; keep it pending rather than claiming readiness.
        requirement.evidence_note = (
            f"Attached {artifact.kind.value} '{artifact.title}' is not the kind that "
            f"satisfies a {requirement.kind.value} requirement."
        )
    await db.commit()
    return artifact


async def _resolve_source_label(db: AsyncSession, source_type: str, source_id: UUID) -> str | None:
    if source_type == "legal_draft":
        draft = await db.get(LegalDraft, source_id)
        return draft.title if draft else None
    if source_type == "evidence_bundle":
        bundle = await db.get(EvidenceBundle, source_id)
        return bundle.title if bundle else None
    if source_type == "document":
        doc = await db.get(Document, source_id)
        return doc.display_name or doc.filename if doc else None
    return None


# --- assembly -----------------------------------------------------------------


async def assemble_package(
    db: AsyncSession, actor: ActorContext, package_id: UUID
) -> tuple[FilingPackage, Path]:
    """Builds the filing packet as a zip: index, list of dates, memo of
    parties, vakalatnama checklist, court-fee endorsement, annexure bundle.

    Returns the refreshed package and the file path of the assembled packet.
    """
    package = await get_package(db, actor, package_id)
    await _access(db, actor, package.matter_id, MatterAccessLevel.WORK)
    matter = await db.get(Matter, package.matter_id)

    relative = Path("filing_packages") / str(package.matter_id) / f"{package.id}.zip"
    target = (settings.storage_root / relative).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        index_lines = [f"# {package.title}", f"Matter: {matter.title}", f"Court: {matter.court_name or 'not recorded'}", ""]

        # List of dates — from the timeline and hearings, oldest first.
        deadlines = list(
            (
                await db.scalars(
                    select(MatterDeadline)
                    .where(MatterDeadline.matter_id == package.matter_id)
                    .order_by(MatterDeadline.calculated_date)
                )
            ).all()
        )
        hearings = list(
            (
                await db.scalars(
                    select(Hearing)
                    .where(Hearing.matter_id == package.matter_id)
                    .order_by(Hearing.scheduled_for)
                )
            ).all()
        )
        date_lines = ["# List of Dates", ""]
        for d in deadlines:
            date_lines.append(f"{d.calculated_date} — {d.title}")
        for h in hearings:
            date_lines.append(f"{h.scheduled_for.date()} — Hearing: {h.purpose or 'listed'}")
        archive.writestr("1-list-of-dates.md", "\n".join(date_lines))
        index_lines.append(f"1. List of dates ({len(deadlines) + len(hearings)} entries)")

        # Memo of parties.
        parties = list(
            (
                await db.scalars(
                    select(MatterParty).where(MatterParty.matter_id == package.matter_id).order_by(MatterParty.role, MatterParty.name)
                )
            ).all()
        )
        party_lines = ["# Memo of Parties", ""]
        for p in parties:
            party_lines.append(f"- {p.role.value.title()}: {p.name}")
        archive.writestr("2-memo-of-parties.md", "\n".join(party_lines))
        index_lines.append(f"2. Memo of parties ({len(parties)} parties)")

        # Vakalatnama checklist.
        vakalat = ["# Vakalatnama Checklist", "", "- [ ] Client signed and executed", "- [ ] Advocate accepted", "- [ ] Enrolment number recorded", "- [ ] Court and case number endorsed"]
        archive.writestr("3-vakalatnama-checklist.md", "\n".join(vakalat))
        index_lines.append("3. Vakalatnama checklist")

        # Court fee endorsement.
        court_fee = ["# Court Fee Endorsement", ""]
        fee_artifacts = [a for a in package.artifacts if a.kind == FilingArtifactKind.COURT_FEE]
        if fee_artifacts:
            for a in fee_artifacts:
                court_fee.append(f"- {a.title}: {a.source_label or a.source_id}")
        else:
            court_fee.append("- No court-fee calculation recorded yet — compute before filing.")
        archive.writestr("4-court-fee.md", "\n".join(court_fee))
        index_lines.append("4. Court fee endorsement")

        # Annexure bundle — evidence mapped to the pleaded issues.
        issues = list(
            (
                await db.scalars(
                    select(LitigationIssue).where(LitigationIssue.matter_id == package.matter_id)
                )
            ).all()
        )
        issue_ids = [issue.id for issue in issues]
        item_ids = (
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
            list((await db.scalars(select(EvidenceItem).where(EvidenceItem.id.in_(item_ids)))).all())
            if item_ids
            else []
        )
        manifest = io.StringIO()
        writer = csv.writer(manifest)
        writer.writerow(["No.", "Title", "Kind", "Source"])
        index_lines.append(f"5. Annexures ({len(items)} items)")
        for idx, item in enumerate(items, 1):
            doc = await db.get(Document, item.document_id) if item.document_id else None
            writer.writerow([idx, item.title, item.kind.value, doc.filename if doc else ""])
            if doc and doc.storage_key:
                from app.services.documents.storage import resolve_storage_key

                source = resolve_storage_key(doc.storage_key)
                if source.exists():
                    archive.write(source, arcname=f"annexures/{idx:03d}-{Path(doc.filename).name}")
        archive.writestr("5-annexure-manifest.csv", manifest.getvalue())

        index_lines.extend(["", "Generated by Junior Lawyer — filing readiness engine.", ""])
        archive.writestr("INDEX.md", "\n".join(index_lines))

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    package.generated_storage_key = relative.as_posix()
    package.sha256 = digest
    await db.commit()
    await db.refresh(package)
    return package, target
