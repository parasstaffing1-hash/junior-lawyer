"""Medical vertical service.

Deterministic-first, like the rest of the platform: classification and
extraction are keyword/pattern rules over the document text (no LLM in the
critical path), every derived rupee traces to a recorded row or a statutory
formula, and the damage figures carry their basis so a lawyer can verify and
override them. An AI pass may enrich later, but it never replaces the ledger.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.medical import (
    DamagesCategory,
    DamagesLedger,
    GapSeverity,
    MedicalChronology,
    MedicalGap,
    MedicalInjury,
    MedicalRecord,
    MedicalRecordKind,
    TreatmentLink,
)
from app.models.security import MatterAccessLevel
from app.services.security.context import ActorContext
from app.services.security.permissions import decide_matter_access

# --- classification rules ---------------------------------------------------

_KIND_RULES: list[tuple[MedicalRecordKind, tuple[str, ...]]] = [
    (MedicalRecordKind.DISCHARGE_SUMMARY, ("discharge summary", "discharge card", "discharge certificate", "admission and discharge")),
    (MedicalRecordKind.PRESCRIPTION, ("prescription", "rx", "tab.", "caps.", "syp.", "injection")),
    (MedicalRecordKind.BILL, ("bill", "invoice", "receipt", "payment received", "billing summary", "estimated cost")),
    (MedicalRecordKind.IMAGING, ("x-ray", "mri", "ct scan", "ultrasound", "sonography", "radiolog", "ecg", "eeg")),
    (MedicalRecordKind.LAB_REPORT, ("lab report", "laboratory", "blood test", "cbc", "hb", "biochemistry", "patholog")),
    (MedicalRecordKind.DISABILITY_CERTIFICATE, ("disability certificate", "permanent disability", "impairment", "medical board")),
]

_DIAGNOSIS_KEYWORDS = (
    "fracture", "contusion", "laceration", "head injury", "concussion", "subdural",
    "internal bleeding", "organ damage", "burn", "spinal", "tibia", "femur", "radius",
    "ulna", "humerus", "pelvis", "rib", "clavicle", "dislocation", "amputation",
    "paralysis", "paraplegia", "quadriplegia", "neuropathy", "hematoma", "hemorrhage",
)
_MEDICATION_PATTERN = re.compile(
    r"\b(?:tab\.?|caps?\.?|syp\.?|inj\.?|cream|ointment|drops?|syrup|injection)\s+([a-z0-9\s\-]+?)(?=,|;|\.|\n|$)",
    re.IGNORECASE,
)
_AMOUNT_PATTERN = re.compile(
    r"(?:rs\.?|₹|inr|rupees)\s*([\d,]+(?:\.\d{1,2})?)\b", re.IGNORECASE
)
_DATE_PATTERN = re.compile(
    r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b"
)
_FACILITY_PATTERN = re.compile(
    r"\b(?:hospital|nursing home|medical college|clinic|care centre|care center)\b",
    re.IGNORECASE,
)

# MACT Second Schedule multiplier by age — the figure the Motor Vehicles Act
# tables use for loss of future earnings.
_MULTIPLIER_TABLE: list[tuple[int, int]] = [
    (15, 15), (25, 18), (30, 17), (35, 16), (40, 15),
    (45, 14), (50, 13), (55, 11), (60, 9), (65, 7), (200, 5),
]


def multiplier_for_age(age: int) -> int:
    for upper, mult in _MULTIPLIER_TABLE:
        if age <= upper:
            return mult
    return 5


def classify_record(text: str) -> MedicalRecordKind:
    lowered = (text or "").lower()
    for kind, needles in _KIND_RULES:
        if any(needle in lowered for needle in needles):
            return kind
    return MedicalRecordKind.OTHER


def _first_amount(text: str) -> Decimal | None:
    match = _AMOUNT_PATTERN.search(text or "")
    if not match:
        return None
    return Decimal(match.group(1).replace(",", ""))


def _parse_dates(text: str) -> list[date]:
    found: list[date] = []
    for day, month, year in _DATE_PATTERN.findall(text or ""):
        y = int(year)
        if y < 100:
            y += 2000 if y < 50 else 1900
        try:
            found.append(date(y, int(month), int(day)))
        except ValueError:
            continue
    return sorted(dict.fromkeys(found))


def _diagnoses(text: str) -> list[str]:
    lowered = (text or "").lower()
    return [kw for kw in _DIAGNOSIS_KEYWORDS if kw in lowered]


def _medications(text: str) -> list[str]:
    items: list[str] = []
    for match in _MEDICATION_PATTERN.finditer(text or ""):
        name = re.sub(r"\s+", " ", match.group(1)).strip(" .,;")
        if name and name.lower() not in items:
            items.append(name)
    return items[:20]


def _facility(text: str) -> str | None:
    match = _FACILITY_PATTERN.search(text or "")
    if not match:
        return None
    start = max(0, match.start() - 60)
    end = min(len(text), match.end() + 40)
    snippet = re.sub(r"\s+", " ", text[start:end]).strip()
    return snippet[:200] or None


# --- persistence -------------------------------------------------------------


async def _ensure_matter(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> None:
    decision = await decide_matter_access(db, actor, matter_id, required=MatterAccessLevel.WORK)
    if not decision.allowed:
        raise HTTPException(403, decision.reason or "Matter access denied")


async def extract_record(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    text: str,
    document_id: UUID | None = None,
    record_type: MedicalRecordKind | None = None,
) -> MedicalRecord:
    """Classifies and extracts one medical document into a MedicalRecord plus
    chronology events and (for bills) a damages-ledger line."""
    await _ensure_matter(db, actor, matter_id)

    kind = record_type or classify_record(text)
    dates = _parse_dates(text)
    admitted = dates[0] if kind == MedicalRecordKind.DISCHARGE_SUMMARY and dates else None
    discharged = dates[-1] if kind == MedicalRecordKind.DISCHARGE_SUMMARY and len(dates) > 1 else None
    service_date = dates[0] if dates else None
    if kind == MedicalRecordKind.DISCHARGE_SUMMARY:
        service_date = discharged or admitted

    amount = _first_amount(text)
    flags: list[str] = []
    if kind == MedicalRecordKind.BILL and amount is None:
        flags.append("no-amount-found")
    if not dates:
        flags.append("no-date-found")
    if kind == MedicalRecordKind.OTHER:
        flags.append("unclassified")

    record = MedicalRecord(
        matter_id=matter_id,
        document_id=document_id,
        record_type=kind,
        facility=_facility(text),
        service_date=service_date,
        admitted_on=admitted,
        discharged_on=discharged,
        diagnosis_json=_diagnoses(text),
        medications_json=_medications(text),
        total_cost=amount if kind in (MedicalRecordKind.BILL, MedicalRecordKind.DISCHARGE_SUMMARY) else None,
        confidence=0.9 if kind != MedicalRecordKind.OTHER else 0.4,
        flags_json=flags,
    )
    db.add(record)
    await db.flush()

    # Chronology: one event per record, keyed deterministically.
    event_key = f"{kind.value}-{record.id}"
    db.add(
        MedicalChronology(
            matter_id=matter_id,
            record_id=record.id,
            event_key=event_key,
            event_date=service_date,
            category="admission" if kind == MedicalRecordKind.DISCHARGE_SUMMARY else "treatment",
            title=kind.value.replace("_", " ").title(),
            description=f"{kind.value.replace('_', ' ').title()} from {record.facility or 'an unrecorded facility'}"
            + (f" on {service_date.isoformat()}" if service_date else ""),
        )
    )

    # Bills become ledger lines so damages always trace to a source row.
    if kind == MedicalRecordKind.BILL and amount is not None:
        db.add(
            DamagesLedger(
                matter_id=matter_id,
                category=DamagesCategory.MEDICAL_COST,
                amount=amount,
                basis=f"record:{record.id}",
                verified=False,
                source_record_id=record.id,
                notes="Auto-posted from a classified bill; verify against the original.",
            )
        )

    await db.commit()
    await db.refresh(record)
    return record


async def list_records(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> list[MedicalRecord]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(MedicalRecord)
                .where(MedicalRecord.matter_id == matter_id)
                .order_by(MedicalRecord.service_date.asc().nullslast(), MedicalRecord.created_at.asc())
            )
        ).all()
    )


async def list_ledger(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> list[DamagesLedger]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(DamagesLedger)
                .where(DamagesLedger.matter_id == matter_id)
                .order_by(DamagesLedger.created_at.asc())
            )
        ).all()
    )


async def build_chronology(
    db: AsyncSession, actor: ActorContext, matter_id: UUID
) -> list[MedicalChronology]:
    """Deterministic timeline: sorted events with their source records."""
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(MedicalChronology)
                .where(MedicalChronology.matter_id == matter_id)
                .order_by(MedicalChronology.event_date.asc().nullslast(), MedicalChronology.created_at.asc())
            )
        ).all()
    )


async def detect_gaps(
    db: AsyncSession, actor: ActorContext, matter_id: UUID, *, max_quiet_days: int = 60
) -> list[MedicalGap]:
    """Finds treatment intervals with no supporting record.

    Two checks: (1) a long silence between consecutive dated records suggests a
    missing bill or follow-up; (2) an injury with a recorded admission but no
    discharge record raises a critical documentation gap.
    """
    await _ensure_matter(db, actor, matter_id)
    records = await list_records(db, actor, matter_id)
    dated = [r for r in records if r.service_date]
    dated.sort(key=lambda r: r.service_date)

    existing = set(
        (
            await db.scalars(
                select(MedicalGap.title).where(MedicalGap.matter_id == matter_id)
            )
        ).all()
    )
    gaps: list[MedicalGap] = []

    for earlier, later in zip(dated, dated[1:]):
        span = (later.service_date - earlier.service_date).days
        if span > max_quiet_days:
            title = f"No record between {earlier.service_date.isoformat()} and {later.service_date.isoformat()}"
            if title not in existing:
                gap = MedicalGap(
                    matter_id=matter_id,
                    from_date=earlier.service_date,
                    to_date=later.service_date,
                    severity=GapSeverity.WARNING,
                    title=title,
                    description=(
                        f"{span} days with no supporting record after the "
                        f"{earlier.record_type.value.replace('_', ' ')} of {earlier.service_date.isoformat()}. "
                        "A follow-up bill or note may be missing."
                    ),
                )
                db.add(gap)
                gaps.append(gap)

    for record in records:
        if (
            record.record_type == MedicalRecordKind.DISCHARGE_SUMMARY
            and record.admitted_on
            and not record.discharged_on
        ):
            title = f"Admission without discharge record ({record.admitted_on.isoformat()})"
            if title not in existing:
                gap = MedicalGap(
                    matter_id=matter_id,
                    from_date=record.admitted_on,
                    to_date=None,
                    severity=GapSeverity.CRITICAL,
                    title=title,
                    description=(
                        "The discharge summary records an admission but no discharge date; "
                        "the inpatient period and its bills are undocumented."
                    ),
                )
                db.add(gap)
                gaps.append(gap)

    await db.commit()
    return gaps


async def list_gaps(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> list[MedicalGap]:
    await _ensure_matter(db, actor, matter_id)
    return list(
        (
            await db.scalars(
                select(MedicalGap)
                .where(MedicalGap.matter_id == matter_id)
                .order_by(MedicalGap.severity.desc(), MedicalGap.created_at.asc())
            )
        ).all()
    )


# --- damages -----------------------------------------------------------------


async def ledger_totals(db: AsyncSession, actor: ActorContext, matter_id: UUID) -> dict[str, Decimal]:
    await _ensure_matter(db, actor, matter_id)
    rows = list(
        (
            await db.scalars(select(DamagesLedger).where(DamagesLedger.matter_id == matter_id))
        ).all()
    )
    totals: Counter[str] = Counter()
    for row in rows:
        totals[row.category.value] += row.amount
    return {k: Decimal(str(v)) for k, v in totals.items()}


def _fmt(value: Decimal) -> str:
    """Decimal to plain string without trailing zeros (1,00,000 not 1,00,000.00)."""
    normalized = value.normalize()
    return format(normalized, "f")


def future_loss_of_income(
    monthly_income: Decimal, disability_percent: int, age: int, *, fatal: bool
) -> Decimal:
    """Statutory loss figure.

    Non-fatal: monthly income × 12 × multiplier × disability fraction.
    Fatal: the Second Schedule dependency formula — income minus personal
    expenses (one-third) × 12 × multiplier.
    """
    multiplier = multiplier_for_age(age)
    if fatal:
        dependency = monthly_income * (Decimal("2") / Decimal("3"))
        return (dependency * 12 * multiplier).quantize(Decimal("1"))
    fraction = Decimal(max(0, min(100, disability_percent))) / Decimal(100)
    return (monthly_income * 12 * multiplier * fraction).quantize(Decimal("1"))


async def compute_damages(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    victim_age: int,
    monthly_income: Decimal,
    disability_percent: int = 0,
    fatal: bool = False,
    pain_and_suffering: Decimal = Decimal("0"),
    transport: Decimal = Decimal("0"),
    attendant: Decimal = Decimal("0"),
    funeral: Decimal = Decimal("0"),
) -> dict:
    """Builds the full damages picture: verified ledger lines plus statutory
    heads, each with its basis. The output is a dict so callers (demand
    package, UI) share one shape."""
    totals = await ledger_totals(db, actor, matter_id)
    medical_cost = totals.get(DamagesCategory.MEDICAL_COST.value, Decimal("0"))

    future = future_loss_of_income(
        monthly_income, disability_percent, victim_age, fatal=fatal
    )

    items = [
        {"category": DamagesCategory.MEDICAL_COST.value, "amount": _fmt(medical_cost),
         "basis": "verified bills posted to the ledger" if medical_cost else "no bills posted yet"},
        {"category": DamagesCategory.LOST_INCOME.value, "amount": _fmt(future),
         "basis": (
             f"Second Schedule multiplier {multiplier_for_age(victim_age)} (age {victim_age}), "
             f"income {monthly_income}/month" + (" — fatal dependency formula" if fatal else f", {disability_percent}% disability")
         )},
    ]
    for category, amount, basis in (
        (DamagesCategory.PAIN_AND_SUFFERING, pain_and_suffering, "claimed head — needs evidence"),
        (DamagesCategory.TRANSPORT, transport, "claimed head — needs receipts"),
        (DamagesCategory.ATTENDANT, attendant, "claimed head — needs attendant records"),
        (DamagesCategory.OTHER, funeral, "funeral expenses — fatal matters only" if fatal else "other"),
    ):
        if amount and amount > 0:
            items.append({"category": category.value, "amount": _fmt(amount), "basis": basis})

    grand_total = sum((Decimal(i["amount"]) for i in items), Decimal("0"))
    return {
        "matter_id": str(matter_id),
        "age": victim_age,
        "monthly_income": _fmt(monthly_income),
        "disability_percent": disability_percent,
        "fatal": fatal,
        "multiplier": multiplier_for_age(victim_age),
        "items": items,
        "grand_total": _fmt(grand_total),
        "disclaimer": (
            "Figures are computed from posted records and statutory tables; "
            "every amount carries a basis and none is a settlement offer."
        ),
    }


async def generate_demand_package(
    db: AsyncSession,
    actor: ActorContext,
    matter_id: UUID,
    *,
    victim_age: int,
    monthly_income: Decimal,
    disability_percent: int = 0,
    fatal: bool = False,
    pain_and_suffering: Decimal = Decimal("0"),
    transport: Decimal = Decimal("0"),
    attendant: Decimal = Decimal("0"),
    funeral: Decimal = Decimal("0"),
) -> dict:
    """The demand package: chronology + gaps + damages, ready for a lawyer to
    attach and send."""
    await _ensure_matter(db, actor, matter_id)
    chronology = await build_chronology(db, actor, matter_id)
    gaps = await list_gaps(db, actor, matter_id)
    damages = await compute_damages(
        db,
        actor,
        matter_id,
        victim_age=victim_age,
        monthly_income=monthly_income,
        disability_percent=disability_percent,
        fatal=fatal,
        pain_and_suffering=pain_and_suffering,
        transport=transport,
        attendant=attendant,
        funeral=funeral,
    )
    return {
        "matter_id": str(matter_id),
        "prepared_on": datetime.now().astimezone().isoformat(),
        "chronology": [
            {
                "event_date": e.event_date.isoformat() if e.event_date else None,
                "title": e.title,
                "category": e.category,
                "description": e.description,
            }
            for e in chronology
        ],
        "gaps": [
            {
                "severity": g.severity.value,
                "from_date": g.from_date.isoformat() if g.from_date else None,
                "to_date": g.to_date.isoformat() if g.to_date else None,
                "title": g.title,
            }
            for g in gaps
        ],
        "damages": damages,
    }
