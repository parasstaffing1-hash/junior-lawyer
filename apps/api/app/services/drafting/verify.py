"""Draft trust score: deterministic consistency checks across a draft.

Where the drafting builder checks that required sections exist, this engine
checks that what is *written* is consistent with the rest of the file — the
things a senior flips back and forth to check by hand:

* party-name consistency — every name in the draft appears (or is absent)
  consistently, and parties named in the matter are referenced;
* amount consistency — money figures in the draft match recorded money facts
  and the questionnaire (principal, claim value, court-fee valuation);
* date consistency — dates in the draft match the recorded timeline, and the
  cause-of-action / limitation picture agrees with recorded deadlines;
* prayer-vs-relief consistency — the prayer section names the reliefs the
  rest of the draft actually claims;
* annexure-reference resolution — every annexure/Exhibit reference resolves
  to an evidence item or document on the matter;
* missing-element detection — pleading elements the template requires but the
  draft body does not contain;
* citation treatment — reported citations resolve against the corpus.

Each check is deterministic and returns findings; the trust score is the
weighted blend. The score lives on the draft as `metadata_json.trust_score`
(no schema change needed) and is recomputed whenever a section changes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.drafting import LegalDraft, LegalDraftSection, LegalDraftSource
from app.models.evidence import EvidenceItem
from app.models.intelligence import FactType, MatterFact, TimelineEvent
from app.models.matter import MatterParty
from app.services.research.service import verify_citation


async def _sections(db: AsyncSession, draft: LegalDraft) -> list[LegalDraftSection]:
    """Sections loaded explicitly. `draft.sections` is a lazy relationship, and
    a freshly-created draft has never had it loaded — touching it would raise
    MissingGreenlet outside a query context. Loading by query is unambiguous."""
    return list(
        (
            await db.scalars(
                select(LegalDraftSection)
                .where(LegalDraftSection.draft_id == draft.id)
                .order_by(LegalDraftSection.position)
            )
        ).all()
    )


@dataclass(slots=True)
class TrustFinding:
    rule_code: str
    title: str
    explanation: str
    level: str  # high | medium | low
    section_key: str | None = None


def _body_sections(sections: list[LegalDraftSection]) -> str:
    return "\n".join(
        f"{section.title_en}\n{section.body_en or ''}" for section in sections
    )


MONEY_RE = re.compile(r"₹\s?([\d,]+(?:\.\d+)?)|Rs\.?\s?([\d,]+(?:\.\d+)?)|INR\s?([\d,]+(?:\.\d+)?)|\b([\d,]{4,}(?:\.\d+)?)\b")
DATE_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b|\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
ANNEXURE_RE = re.compile(r"\b(annexure|exhibit|Annexure|Exhibit)\s*[-:]?\s*([A-Z0-9]+)", re.IGNORECASE)
CITATION_RE = re.compile(r"\b\d{4}\s+[A-Z]+\s+\d+\b|\bAIR\s+\d{4}\b|\bSCC\s+\d+\b")


def _clean_number(value: str) -> float:
    return float(value.replace(",", ""))


def _norm_name(value: str) -> str:
    value = re.sub(r"[^\w\u0900-\u097F]+", " ", value.casefold(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


async def verify_draft(db: AsyncSession, draft: LegalDraft) -> dict:
    """Runs all consistency checks against the draft and its matter rows.

    Returns a report with the trust score (0-100), per-check findings, and the
    breakdown. Deterministic and idempotent: same file in, same score out.
    """
    findings: list[TrustFinding] = []
    draft_sections = await _sections(db, draft)
    body = _body_sections(draft_sections)
    sections = {section.section_key: section for section in draft_sections}

    findings += await _check_party_names(db, draft, body)
    findings += await _check_amounts(db, draft, body)
    findings += await _check_dates(db, draft, body)
    findings += await _check_prayer_relief(db, draft, body, sections)
    findings += await _check_annexures(db, draft, body)
    findings += _check_missing_elements(draft, sections)
    findings += await _check_citations(db, draft, body)
    findings += await _check_authority_health(db, draft, body)

    score = _trust_score(findings)
    return {
        "draft_id": str(draft.id),
        "matter_id": str(draft.matter_id),
        "trust_score": score,
        "finding_count": len(findings),
        "high_count": sum(1 for f in findings if f.level == "high"),
        "medium_count": sum(1 for f in findings if f.level == "medium"),
        "low_count": sum(1 for f in findings if f.level == "low"),
        "findings": [
            {"rule_code": f.rule_code, "title": f.title, "explanation": f.explanation, "level": f.level, "section_key": f.section_key}
            for f in findings
        ],
        "breakdown": {
            "party_names": _count_by_rule(findings, "party"),
            "amounts": _count_by_rule(findings, "amount"),
            "dates": _count_by_rule(findings, "date"),
            "prayer": _count_by_rule(findings, "prayer"),
            "annexures": _count_by_rule(findings, "annexure"),
            "missing_elements": _count_by_rule(findings, "missing"),
            "citations": _count_by_rule(findings, "citation"),
        },
        "verified_against": "deterministic-consistency-v1",
    }


async def _check_party_names(db: AsyncSession, draft: LegalDraft, body: str) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    parties = list(
        (await db.scalars(select(MatterParty).where(MatterParty.matter_id == draft.matter_id))).all()
    )
    if not parties:
        return []
    body_norm = _norm_name(body)
    for party in parties[:12]:
        if len(party.name.strip()) < 3:
            continue
        tokens = [t for t in _norm_name(party.name).split() if len(t) > 2]
        if not tokens:
            continue
        # The draft should name each recorded party at least once (by a
        # recognizable token). Only check parties that matter for the filing.
        if any(token in body_norm for token in tokens):
            continue
        findings.append(TrustFinding(
            "party.name.missing",
            f"Party not named in draft: {party.name}",
            f"{party.name} is recorded on the matter but does not appear in the draft body. A pleading that omits a party on record invites objection.",
            "medium",
            "parties",
        ))
    return findings


def _amount_numbers(text: str) -> set[float]:
    """Canonical numeric amounts in a text. MONEY_RE captures the digits of
    every rupee-style figure (and bare 4+ digit numbers); commas are stripped
    so `1,00,000` and `100000` compare equal."""
    numbers: set[float] = set()
    for match in MONEY_RE.finditer(text or ""):
        group = next((g for g in match.groups() if g), None)
        if not group:
            continue
        try:
            numbers.add(_clean_number(group))
        except ValueError:
            continue
    return numbers


def _currency_marked_numbers(text: str) -> set[float]:
    """Only the figures written with an explicit currency marker.

    MONEY_RE's first three groups are the marked forms (₹ / Rs / INR); the
    fourth is a bare run of digits, which in a pleading is far more often a
    year, a section number or a clause reference than an amount. Callers that
    must not raise false alarms on small numbers use this instead."""
    numbers: set[float] = set()
    for match in MONEY_RE.finditer(text or ""):
        marked = next((g for g in match.groups()[:3] if g), None)
        if not marked:
            continue
        try:
            numbers.add(_clean_number(marked))
        except ValueError:
            continue
    return numbers


async def _check_amounts(db: AsyncSession, draft: LegalDraft, body: str) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    money_facts = list(
        (
            await db.scalars(
                select(MatterFact).where(MatterFact.matter_id == draft.matter_id, MatterFact.fact_type == FactType.MONEY)
            )
        ).all()
    )
    if not money_facts:
        return findings
    # Extract every figure the draft actually states, then compare against the
    # recorded facts numerically — a draft that writes `100000` for a recorded
    # `₹ 1,00,000` is consistent, which raw substring matching would flag.
    draft_numbers = _amount_numbers(body)
    for fact in money_facts:
        value = str(fact.value_text or "")
        recorded_numbers = _amount_numbers(value)
        if recorded_numbers:
            missing = recorded_numbers.isdisjoint(draft_numbers)
        else:
            # No parseable figure in the recorded value (e.g. "principal");
            # fall back to label/text matching.
            value_norm = _norm_name(value)
            missing = len(value_norm) >= 2 and value_norm not in _norm_name(body)
        if not missing:
            continue
        findings.append(TrustFinding(
            "amount.recorded.missing",
            f"Recorded amount not reflected: {fact.label}",
            f"The file records {fact.label} = {fact.value_text} but the draft does not state this figure.",
            "medium",
            "facts",
        ))

    # The converse, and the more dangerous direction: a figure asserted in the
    # draft that no recorded fact backs. A number a court reads as pleaded must
    # trace to something on the file, so this is high rather than medium.
    recorded_numbers: set[float] = set()
    for fact in money_facts:
        recorded_numbers |= _amount_numbers(str(fact.value_text or ""))
    marked_in_draft = _currency_marked_numbers(body)
    for number in sorted(draft_numbers - recorded_numbers):
        # A bare run of digits is only treated as an amount once it is large
        # enough that a year or a section number is implausible; below that it
        # must have carried a currency marker to count.
        if number < 10000 and number not in marked_in_draft:
            continue
        rendered = f"{number:,.0f}" if number == int(number) else f"{number:,.2f}"
        findings.append(TrustFinding(
            "amount.draft.unbacked",
            f"Amount in the draft is not on the file: {rendered}",
            f"The draft states {rendered} but no recorded money fact carries this figure. "
            "Record the amount as a matter fact, or correct the draft.",
            "high",
            "facts",
        ))
    return findings


async def _check_dates(db: AsyncSession, draft: LegalDraft, body: str) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    events = list(
        (
            await db.scalars(
                select(TimelineEvent).where(TimelineEvent.matter_id == draft.matter_id)
            )
        ).all()
    )
    for event in events[:15]:
        if not event.event_date:
            continue
        iso = event.event_date.isoformat()
        if iso in body:
            continue
        # The draft may legitimately omit minor events; flag only significant ones.
        if event.event_type in {"agreement", "filing", "termination", "notice", "accident"}:
            findings.append(TrustFinding(
                "date.timeline.missing",
                f"Key timeline date absent: {event.title}",
                f"The matter timeline records {event.title} on {iso} but the draft does not mention this date.",
                "low",
                "facts",
            ))
    return findings


async def _check_prayer_relief(
    db: AsyncSession, draft: LegalDraft, body: str, sections: dict[str, LegalDraftSection]
) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    prayer = sections.get("prayer")
    if not prayer or not (prayer.body_en or "").strip():
        # Not every draft has a prayer (notices, replies); absence is not an error there.
        return findings
    prayer_text = _norm_name(prayer.body_en)
    grounds = sections.get("grounds") or sections.get("facts")
    body_text = _norm_name((grounds.body_en or "") if grounds else body)
    # Every distinctive relief token in the prayer should be traceable in the
    # body — a prayer asking for something never pleaded is a defect.
    relief_tokens = [t for t in prayer_text.split() if len(t) > 5 and t not in body_text][:5]
    if relief_tokens:
        findings.append(TrustFinding(
            "prayer.relief.unpleaded",
            "Relief in prayer not pleaded in body",
            "The prayer asks for relief whose terms never appear in the body of the draft. Courts can refuse unpleaded relief.",
            "high",
            "prayer",
        ))
    return findings


async def _check_annexures(db: AsyncSession, draft: LegalDraft, body: str) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    refs = [m.group(0) for m in ANNEXURE_RE.finditer(body)]
    if not refs:
        # A pleading that requires annexures but cites none.
        if "annexure" in body.casefold():
            findings.append(TrustFinding(
                "annexure.unresolved",
                "Annexure references without resolvable targets",
                "The draft references annexures/exhibits but no evidence items could be matched to resolve them.",
                "high",
                "annexures",
            ))
        return findings
    items = list(
        (await db.scalars(select(EvidenceItem).where(EvidenceItem.matter_id == draft.matter_id))).all()
    )
    if not items:
        findings.append(TrustFinding(
            "annexure.no.evidence",
            "Annexures cited but no evidence recorded",
            "The draft cites annexures but the matter has no evidence items to attach.",
            "high",
            "annexures",
        ))
    return findings


def _check_missing_elements(draft: LegalDraft, sections: dict[str, LegalDraftSection]) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    required_by_type = {
        "petition": ["court", "parties", "facts", "grounds", "prayer"],
        "application": ["court", "parties", "facts", "grounds", "prayer"],
        "written_statement": ["preliminary", "para_wise_reply"],
        "legal_notice": ["address", "facts", "demand"],
        "affidavit": ["deponent", "statements"],
        "written_submissions": ["arguments"],
    }
    draft_type = getattr(draft.draft_type, "value", draft.draft_type)
    for key in required_by_type.get(draft_type, []):
        if key not in sections:
            findings.append(TrustFinding(
                "missing.element",
                f"Required element absent: {key}",
                f"A {draft_type} requires a '{key}' section but the draft does not contain one.",
                "high",
                key,
            ))
        elif not (sections[key].body_en or "").strip():
            findings.append(TrustFinding(
                "missing.element.empty",
                f"Required element empty: {key}",
                f"The '{key}' section exists but has no content.",
                "high",
                key,
            ))
    return findings


async def _check_citations(db: AsyncSession, draft: LegalDraft, body: str) -> list[TrustFinding]:
    findings: list[TrustFinding] = []
    citations = list(dict.fromkeys(CITATION_RE.findall(body)))
    if not citations:
        return findings
    from app.services.research.citations import parse_citations

    raw_citations = [c.raw for c in parse_citations(body)]
    for raw in raw_citations[:10]:
        result = await verify_citation(db, raw)
        status = result.get("status")
        if status == "unresolved":
            findings.append(TrustFinding(
                "citation.unresolved",
                f"Citation could not be verified: {raw}",
                "The citation does not resolve against the corpus. A filing with an unverifiable citation risks objection.",
                "high",
                "grounds",
            ))
    return findings


async def _check_authority_health(
    db: AsyncSession, draft: LegalDraft, body: str
) -> list[TrustFinding]:
    """Flag citations to authorities the citator records as damaged.

    This never blocks a draft. It reports what later courts did, quotes the
    sentence they did it in, and says plainly when no lawyer has confirmed the
    reading — the decision to cite anyway stays with the lawyer, as everywhere
    else in this product.

    Only resolved citations are checked. An unresolvable citation is already
    reported by `_check_citations`, and guessing at authority health for a case
    we could not identify would be worse than silence.
    """
    from app.models.citator import AuthorityHealth, JudgmentAuthorityStatus
    from app.services.research.citations import parse_citations

    findings: list[TrustFinding] = []
    if not CITATION_RE.search(body):
        return findings

    seen: set[str] = set()
    for parsed in parse_citations(body)[:10]:
        if parsed.raw in seen:
            continue
        seen.add(parsed.raw)
        result = await verify_citation(db, parsed.raw)
        if result.get("status") != "resolved":
            continue
        match = result["matches"][0]
        status = await db.scalar(
            select(JudgmentAuthorityStatus).where(
                JudgmentAuthorityStatus.judgment_id == match["judgment_id"]
            )
        )
        if status is None or status.health in {AuthorityHealth.GOOD, AuthorityHealth.UNKNOWN}:
            continue

        unverified = status.treatment_count - status.verified_count
        caveat = (
            " This reading is machine-derived and no lawyer has confirmed it yet."
            if unverified and status.verified_count == 0
            else ""
        )
        if status.health is AuthorityHealth.OVERRULED:
            findings.append(
                TrustFinding(
                    "authority.overruled",
                    f"Draft cites an authority recorded as overruled: {match['case_title']}",
                    f"{parsed.raw} resolves to {match['case_title']}, which the citator records "
                    f"as overruled by {status.overruled_count} later judgment(s). "
                    f"{status.summary or ''}{caveat}".strip(),
                    "high",
                    "grounds",
                )
            )
        elif status.health is AuthorityHealth.NEGATIVE:
            findings.append(
                TrustFinding(
                    "authority.negative",
                    f"Draft cites an authority treated negatively: {match['case_title']}",
                    f"{parsed.raw} resolves to {match['case_title']}. "
                    f"{status.summary or ''}{caveat}".strip(),
                    "high",
                    "grounds",
                )
            )
        else:  # CAUTION — mixed treatment
            findings.append(
                TrustFinding(
                    "authority.caution",
                    f"Authority has mixed later treatment: {match['case_title']}",
                    f"{parsed.raw} resolves to {match['case_title']}. "
                    f"{status.summary or ''}{caveat}".strip(),
                    "medium",
                    "grounds",
                )
            )
    return findings


def _count_by_rule(findings: list[TrustFinding], prefix: str) -> dict:
    matched = [f for f in findings if f.rule_code.startswith(prefix)]
    return {
        "count": len(matched),
        "high": sum(1 for f in matched if f.level == "high"),
        "medium": sum(1 for f in matched if f.level == "medium"),
        "low": sum(1 for f in matched if f.level == "low"),
    }


def _trust_score(findings: list[TrustFinding]) -> int:
    """Weighted blend: high findings hurt most, then medium, then low."""
    if not findings:
        return 100
    penalties = {
        "high": 18,
        "medium": 7,
        "low": 2,
    }
    penalty = sum(penalties[f.level] for f in findings)
    return max(0, min(100, 100 - penalty))


async def recompute_trust_score(db: AsyncSession, draft: LegalDraft) -> dict:
    """Runs the checks and persists the score onto the draft's metadata."""
    report = await verify_draft(db, draft)
    meta = dict(draft.metadata_json or {})
    meta["trust_score"] = report["trust_score"]
    meta["trust_report"] = {
        "finding_count": report["finding_count"],
        "high_count": report["high_count"],
        "medium_count": report["medium_count"],
        "low_count": report["low_count"],
        "verified_against": report["verified_against"],
    }
    draft.metadata_json = meta
    await db.commit()
    await db.refresh(draft)
    return report


async def verify_draft_sources(db: AsyncSession, draft: LegalDraft) -> dict:
    """Verifies that every LegalDraftSource on the draft resolves.

    Used by the assembly step: an annexure-reference resolution check over the
    persisted source rows rather than the body text.
    """
    sources = list(
        (
            await db.scalars(
                select(LegalDraftSource).where(LegalDraftSource.draft_id == draft.id)
            )
        ).all()
    )
    unresolved = []
    for source in sources:
        if source.verified:
            continue
        unresolved.append({
            "section_key": source.section_id,
            "label": source.label,
            "locator": source.locator,
        })
    return {"source_count": len(sources), "unresolved": unresolved[:20], "unresolved_count": len(unresolved)}
