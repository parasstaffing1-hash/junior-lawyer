"""Examination planning: a question tree for one witness.

Built deterministically from what the file already records, in the three
statutory phases of Indian evidence practice — examination-in-chief, cross,
re-examination (Section 138, Evidence Act, 1872). Each question carries its
purpose, the document it should confront the witness with, the expected answer
and follow-up suggestions, so a junior can run with it and a senior can see at
a glance what each line is aimed at.

Nothing here predicts answers or scores witnesses: it surfaces what the file
says the witness can establish, and where the file already contradicts itself.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import (
    EvidenceItem,
    EvidenceIssueLink,
    EvidenceWitness,
    EvidenceWitnessLink,
    ExaminationPhase,
    LitigationIssue,
)
from app.models.intelligence import (
    ContradictionStatus,
    FactStatus,
    MatterContradiction,
    MatterFact,
    MatterStatement,
)
from app.models.security import MatterAccessLevel
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access


async def _access(db: AsyncSession, actor: ActorContext, matter_id: UUID, required=MatterAccessLevel.VIEW) -> None:
    decision = await decide_matter_access(db, actor, matter_id, required=required)
    if not decision.allowed:
        raise HTTPException(403, decision.reason)


def _expected_answer(statement_kind: str) -> str:
    return {
        "claim": "Witness states the fact in issue as claimed.",
        "admission": "Witness concedes the fact — record it verbatim and stop.",
        "denial": "Witness denies the fact — be ready with the contradicting document.",
        "statement": "Witness restates the recorded version; compare for consistency.",
    }.get(statement_kind, "Witness gives the recorded version; compare against the source.")


def _follow_ups(statement_kind: str) -> list[str]:
    return {
        "claim": [
            "How do you know this personally?",
            "Which document supports what you just said?",
            "Who else was present?",
        ],
        "admission": [
            "Is that your signature/statement?",
            "Is there any qualification to what you have just admitted?",
        ],
        "denial": [
            "Are you aware this document says the opposite?",
            "Is your denial based on personal knowledge?",
        ],
        "statement": [
            "Is this your earlier statement?",
            "Why does it differ from what you now say?",
        ],
    }.get(statement_kind, ["Why do you say that?", "On what basis do you know this?"])


async def build_examination_plan(
    db: AsyncSession,
    actor: ActorContext,
    witness_id: UUID,
    *,
    phase: str = ExaminationPhase.CROSS,
) -> dict:
    """Builds the question tree for one witness in one phase.

    Deterministic: every question traces to a recorded statement, a linked
    evidence item, or a recorded contradiction — nothing is invented.
    """
    witness = await db.get(EvidenceWitness, witness_id)
    if not witness:
        raise HTTPException(404, "Witness not found")
    await _access(db, actor, witness.matter_id, MatterAccessLevel.WORK)

    links = list(
        (
            await db.scalars(
                select(EvidenceWitnessLink).where(EvidenceWitnessLink.witness_id == witness.id)
            )
        ).all()
    )
    item_ids = [link.evidence_item_id for link in links]
    items = (
        list((await db.scalars(select(EvidenceItem).where(EvidenceItem.id.in_(item_ids)))).all())
        if item_ids
        else []
    )
    item_by_id = {item.id: item for item in items}

    # Issue map for the evidence this witness is linked to — what the file says
    # their testimony will be used to prove.
    issue_ids = set()
    if item_ids:
        issue_links = list(
            (
                await db.scalars(
                    select(EvidenceIssueLink).where(EvidenceIssueLink.evidence_item_id.in_(item_ids))
                )
            ).all()
        )
        issue_ids = {link.issue_id for link in issue_links}
    issues = (
        list((await db.scalars(select(LitigationIssue).where(LitigationIssue.id.in_(issue_ids)))).all())
        if issue_ids
        else []
    )
    issue_by_id = {issue.id: issue for issue in issues}

    # Statements attributed to this witness (by name) or sitting in documents
    # this witness is linked to.
    name_terms = [part.casefold() for part in witness.name.replace(",", " ").split() if len(part) > 2]
    statements = list(
        (
            await db.scalars(
                select(MatterStatement).where(
                    MatterStatement.matter_id == witness.matter_id
                )
            )
        ).all()
    )
    witness_statements = [
        s for s in statements
        if (s.speaker_role and any(term in s.speaker_role.casefold() for term in name_terms))
        or (s.document_id in {i.document_id for i in items if i.document_id})
    ][:40]

    # Contradictions touching facts this witness would speak to.
    contradictions = list(
        (
            await db.scalars(
                select(MatterContradiction).where(
                    MatterContradiction.matter_id == witness.matter_id,
                    MatterContradiction.status == ContradictionStatus.OPEN,
                )
            )
        ).all()
    )

    questions: list[dict] = []
    document_ids = {i.document_id for i in items if i.document_id}

    if phase in {ExaminationPhase.EXAMINATION_IN_CHIEF, "all"}:
        for item in items[:15]:
            issue = issue_by_id.get(
                next((l.issue_id for l in issue_links if l.evidence_item_id == item.id), None)
            )
            questions.append(
                {
                    "phase": "examination-in-chief",
                    "question": (
                        f"Please identify and explain the document '{item.title}' and how you "
                        f"came to be acquainted with it."
                    ),
                    "purpose": (
                        f"Lay the foundation for admitting {item.title} "
                        + (f"in support of issue: {issue.title}." if issue else "as part of the record.")
                    ),
                    "confront_document_id": str(item.id) if item.id else None,
                    "expected_answer": (
                        "Witness identifies the document and describes its provenance and custody."
                    ),
                    "follow_ups": [
                        "Who prepared this document?",
                        "Was it prepared at your instance?",
                        "Can you identify your signature / handwriting on it?",
                    ],
                }
            )

    if phase in {ExaminationPhase.CROSS, "all"}:
        # Cross-examination is aimed at (a) contradicting the witness's own
        # recorded statements, (b) confronting the linked documents, and (c)
        # the issues the other side must prove.
        for statement in witness_statements[:20]:
            questions.append(
                {
                    "phase": "cross",
                    "question": (
                        f"Did you state, on an earlier occasion, that: '{statement.raw_text[:240]}'?"
                    ),
                    "purpose": f"Pin the witness to their recorded {statement.kind.value}.",
                    "confront_document_id": (
                        str(statement.document_id) if statement.document_id else None
                    ),
                    "expected_answer": _expected_answer(statement.kind.value),
                    "follow_ups": _follow_ups(statement.kind.value),
                    "source": {
                        "kind": "statement",
                        "id": str(statement.id),
                        "page_number": statement.page_number,
                    },
                }
            )
        for contradiction in contradictions[:10]:
            questions.append(
                {
                    "phase": "cross",
                    "question": (
                        f"The record contains conflicting values for '{contradiction.label}'. "
                        "Which version is true?"
                    ),
                    "purpose": (
                        f"Confront the witness with an open contradiction on the record "
                        f"({contradiction.severity.value} severity)."
                    ),
                    "confront_document_id": None,
                    "expected_answer": (
                        "Witness either reconciles the versions or undermines one of them; "
                        "record the answer verbatim."
                    ),
                    "follow_ups": [
                        "What is the source of your version?",
                        "Was any document prepared at the time?",
                    ],
                    "source": {"kind": "contradiction", "id": str(contradiction.id)},
                }
            )
        for item in items[:15]:
            questions.append(
                {
                    "phase": "cross",
                    "question": (
                        f"Look at '{item.title}' — is this the document you have been "
                        "describing, and is everything in it accurate?"
                    ),
                    "purpose": f"Test the witness's familiarity with {item.title}.",
                    "confront_document_id": str(item.id) if item.id else None,
                    "expected_answer": (
                        "Witness confirms or disputes contents; any dispute is then pinned to a page."
                    ),
                    "follow_ups": [
                        "Show me the exact line you rely on.",
                        "Was this document prepared before or after the events it records?",
                    ],
                }
            )

    if phase in {ExaminationPhase.RE_EXAMINATION, "all"}:
        for item in items[:8]:
            questions.append(
                {
                    "phase": "re-examination",
                    "question": (
                        f"You were asked about '{item.title}' in cross — is there anything "
                        "you wish to explain or qualify?"
                    ),
                    "purpose": (
                        f"Allow the witness to explain or qualify answers given in cross "
                        f"regarding {item.title}. Do not introduce new matter."
                    ),
                    "confront_document_id": str(item.id) if item.id else None,
                    "expected_answer": (
                        "Witness offers explanation confined to what arose in cross."
                    ),
                    "follow_ups": ["Anything else arising out of cross-examination?"],
                }
            )
    return {
        "witness_id": str(witness.id),
        "witness_name": witness.name,
        "matter_id": str(witness.matter_id),
        "phase": phase,
        "question_count": len(questions),
        "phases_covered": [
            phase
            for phase in (
                ExaminationPhase.EXAMINATION_IN_CHIEF.value,
                ExaminationPhase.CROSS.value,
                ExaminationPhase.RE_EXAMINATION.value,
            )
            if any(q["phase"] == phase for q in questions)
        ],
        "documents_to_confront": [
            {
                "evidence_item_id": str(item.id),
                "title": item.title,
                "kind": item.kind.value,
            }
            for item in items
        ],
        "open_contradictions_available": len(contradictions),
        "recorded_statements_available": len(witness_statements),
        "questions": questions,
        "note": (
            "Deterministic examination plan from the recorded file. Adapt every "
            "question to the live evidence; nothing here is a model's guess."
        ),
    }


async def list_examination_plans(
    db: AsyncSession, actor: ActorContext, witness_id: UUID
) -> list[dict]:
    """Recent examination plans for the witness. Plans are not persisted — they
    are rebuilt deterministically from the file, so the list reconstructs the
    phases that would currently be produced rather than stale snapshots."""
    plan = await build_examination_plan(db, actor, witness_id, phase="all")
    return [plan]
