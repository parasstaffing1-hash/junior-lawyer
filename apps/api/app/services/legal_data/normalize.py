"""Turn raw public-source dumps into the manifest this pipeline accepts.

The ingestion path (`LEGAL_DATA.md`) is deliberately strict: every item needs
an HTTPS source URL on an allowlisted host, an `external_id`, a payload that
validates against the import schema, and — when declared — a `source_sha256`
computed exactly the way the engine computes it. A dump that misses any of
those is rejected item by item, which is correct for legal data but useless as
a first-contact experience with a new corpus.

This module is the adapter in front of that strictness. It takes the shapes
public Indian sources actually publish (India Code exports, court JSON dumps,
CSV extracts) and produces manifests that pass, plus a rejection list naming
exactly what was wrong with everything that did not.

Nothing here fetches anything. It transforms material an operator already has
on disk, which keeps the no-crawling boundary intact.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Iterable

from app.services.legal_data import engine

#: Public dumps disagree about field names for the same thing. Each canonical
#: field maps to the aliases seen in the wild, in priority order.
_STATUTE_ALIASES: dict[str, tuple[str, ...]] = {
    "external_id": ("external_id", "id", "act_id", "actId", "identifier", "slug"),
    "title_en": ("title_en", "title", "act_title", "actName", "name", "long_title"),
    "title_hi": ("title_hi", "title_hindi", "hindi_title"),
    "short_title": ("short_title", "shortTitle", "short_name"),
    "act_number": ("act_number", "actNumber", "number", "act_no"),
    "act_year": ("act_year", "actYear", "year", "enactment_year"),
    "enactment_date": ("enactment_date", "enactmentDate", "date_of_enactment", "assent_date"),
    "ministry": ("ministry", "Ministry"),
    "department": ("department", "Department"),
    "jurisdiction": ("jurisdiction", "country"),
    "state": ("state", "State", "state_name"),
    "source_url": ("source_url", "url", "link", "permalink", "sourceUrl"),
}

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "section_number": ("section_number", "section", "sectionNumber", "number", "no"),
    "heading_en": ("heading_en", "heading", "title", "marginal_note", "sectionTitle"),
    "heading_hi": ("heading_hi", "heading_hindi"),
    "text_en": ("text_en", "text", "content", "body", "sectionText", "description"),
    "text_hi": ("text_hi", "text_hindi", "content_hindi"),
    "effective_from": ("effective_from", "effectiveFrom", "w_e_f", "commencement_date"),
    "effective_to": ("effective_to", "effectiveTo", "repealed_on"),
    "version_label": ("version_label", "version", "amendment_label"),
    "source_url": ("source_url", "url", "link"),
}

_JUDGMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "external_id": ("external_id", "id", "case_id", "caseId", "cnr", "CNR", "doc_id", "tid"),
    "case_title": ("case_title", "title", "case_name", "caseName", "petitioner_respondent"),
    "case_number": ("case_number", "caseNumber", "case_no", "diary_number", "diaryNumber"),
    "neutral_citation": ("neutral_citation", "neutralCitation", "neutral_cite"),
    "court_name": ("court_name", "court", "courtName", "bench_court"),
    "decision_date": (
        "decision_date",
        "date",
        "judgment_date",
        "judgmentDate",
        "decided_on",
        "date_of_decision",
    ),
    "bench_strength": ("bench_strength", "benchStrength", "coram_strength"),
    "source_url": ("source_url", "url", "link", "permalink", "sourceUrl"),
    "language": ("language", "lang"),
}

#: Court name fragments to the level the corpus records. The first match wins,
#: so more specific fragments come first.
_COURT_LEVELS: tuple[tuple[str, str], ...] = (
    ("supreme court", "supreme_court"),
    ("high court", "high_court"),
    ("appellate tribunal", "appellate_tribunal"),
    ("nclat", "appellate_tribunal"),
    ("tribunal", "tribunal"),
    ("nclt", "tribunal"),
    ("mact", "tribunal"),
    ("district", "district_court"),
    ("sessions", "district_court"),
    ("magistrate", "district_court"),
    ("civil judge", "district_court"),
)

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d.%m.%Y",
    "%Y/%m/%d",
    "%d %B %Y",
    "%d %b %Y",
)

_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n+")
_NUMBERED_PARAGRAPH = re.compile(r"^\s*(\d{1,4})\s*[.)]\s+")


class NormalizationError(ValueError):
    """One item could not be normalized. Carries the reason for the report."""


def _pick(raw: dict, aliases: tuple[str, ...]) -> Any:
    for alias in aliases:
        if alias in raw and raw[alias] not in (None, "", []):
            return raw[alias]
    return None


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"[ \t]+", " ", str(value)).strip()
    return text or None


def parse_date(value: Any) -> date | None:
    """Public dumps use at least six date formats. Unparseable yields None,
    never a guess — an invented commencement date is worse than a missing one.
    """
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def court_level_for(court_name: str) -> str:
    """Map a court's name to the corpus level. Unrecognised is `other`, which
    is honest — a wrong level silently mis-ranks the authority."""
    folded = (court_name or "").casefold()
    for fragment, level in _COURT_LEVELS:
        if fragment in folded:
            return level
    return "other"


def split_paragraphs(text: str) -> list[dict]:
    """Split judgment text into numbered paragraphs.

    Indian judgments are cited by paragraph, so the paragraph number is part of
    the record rather than presentation. Where the source already numbers them
    the number is preserved; otherwise position is used and the metadata says
    the number was derived rather than published.
    """
    if not text or not text.strip():
        return []
    blocks = [block.strip() for block in _PARAGRAPH_SPLIT.split(text) if block.strip()]
    paragraphs: list[dict] = []
    for position, block in enumerate(blocks, start=1):
        match = _NUMBERED_PARAGRAPH.match(block)
        if match:
            number = match.group(1)
            body = block[match.end():].strip()
            derived = False
        else:
            number = str(position)
            body = block
            derived = True
        if not body:
            continue
        paragraphs.append(
            {
                "paragraph_number": number,
                "text": body,
                "metadata": {"number_derived": derived, "position": position},
            }
        )
    return paragraphs


def _require(value: Any, field: str) -> Any:
    if value in (None, "", []):
        raise NormalizationError(f"missing required field: {field}")
    return value


def _as_list(value: Any) -> list[str]:
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        parts = re.split(r"\s*[,;|]\s*|\s+and\s+", value)
        return [p.strip() for p in parts if p.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value)]


def _as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    match = re.search(r"\d{1,4}", str(value))
    return int(match.group(0)) if match else None


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


#: Keys that stay in the payload even when empty, because the import schema
#: expects the container and a stable payload hash matters more than brevity.
_KEEP_EMPTY = {"metadata", "sections", "paragraphs", "reported_citations"}


def _drop_empty(payload: dict) -> dict:
    """Remove optional keys that carry nothing, so the payload hash is stable
    rather than varying with how many nulls a given dump happened to carry."""
    return {
        key: value
        for key, value in payload.items()
        if key in _KEEP_EMPTY or value not in (None, "", [], {})
    }


def normalize_statute(
    raw: dict, *, source_code: str = "india_code", jurisdiction: str = "India"
) -> dict:
    """One raw statute record to a `StatuteImportRequest`-shaped payload."""
    title = _clean_text(_pick(raw, _STATUTE_ALIASES["title_en"]))
    external_id = _clean_text(_pick(raw, _STATUTE_ALIASES["external_id"]))
    _require(title, "title_en")
    _require(external_id, "external_id")

    raw_sections = raw.get("sections") or raw.get("provisions") or raw.get("chapters") or []
    if isinstance(raw_sections, dict):
        raw_sections = list(raw_sections.values())
    sections: list[dict] = []
    for entry in raw_sections:
        if not isinstance(entry, dict):
            continue
        number = _clean_text(_pick(entry, _SECTION_ALIASES["section_number"]))
        text_en = _clean_text(_pick(entry, _SECTION_ALIASES["text_en"]))
        if not number or not text_en:
            # A section without a number or without text cannot be cited or
            # compared by hash, so it is dropped rather than half-imported.
            continue
        sections.append(
            _drop_empty(
                {
                    "section_number": number,
                    "provision_type": _clean_text(entry.get("provision_type")) or "section",
                    "heading_en": _clean_text(_pick(entry, _SECTION_ALIASES["heading_en"])),
                    "heading_hi": _clean_text(_pick(entry, _SECTION_ALIASES["heading_hi"])),
                    "text_en": text_en,
                    "text_hi": _clean_text(_pick(entry, _SECTION_ALIASES["text_hi"])),
                    "effective_from": _iso(
                        parse_date(_pick(entry, _SECTION_ALIASES["effective_from"]))
                    ),
                    "effective_to": _iso(parse_date(_pick(entry, _SECTION_ALIASES["effective_to"]))),
                    "version_label": _clean_text(_pick(entry, _SECTION_ALIASES["version_label"])),
                    "source_url": _clean_text(_pick(entry, _SECTION_ALIASES["source_url"])),
                    "metadata": entry.get("metadata")
                    if isinstance(entry.get("metadata"), dict)
                    else {},
                }
            )
        )

    return _drop_empty(
        {
            "source_code": source_code,
            "external_id": external_id,
            "title_en": title,
            "title_hi": _clean_text(_pick(raw, _STATUTE_ALIASES["title_hi"])),
            "short_title": _clean_text(_pick(raw, _STATUTE_ALIASES["short_title"])),
            "act_number": _clean_text(_pick(raw, _STATUTE_ALIASES["act_number"])),
            "act_year": _as_int(_pick(raw, _STATUTE_ALIASES["act_year"])),
            "enactment_date": _iso(parse_date(_pick(raw, _STATUTE_ALIASES["enactment_date"]))),
            "ministry": _clean_text(_pick(raw, _STATUTE_ALIASES["ministry"])),
            "department": _clean_text(_pick(raw, _STATUTE_ALIASES["department"])),
            "jurisdiction": _clean_text(_pick(raw, _STATUTE_ALIASES["jurisdiction"])) or jurisdiction,
            "state": _clean_text(_pick(raw, _STATUTE_ALIASES["state"])),
            "source_url": _clean_text(_pick(raw, _STATUTE_ALIASES["source_url"])),
            "metadata": raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {},
            "sections": sections,
        }
    )


def normalize_judgment(raw: dict, *, source_code: str, jurisdiction: str = "India") -> dict:
    """One raw judgment record to a `JudgmentImportRequest`-shaped payload."""
    title = _clean_text(_pick(raw, _JUDGMENT_ALIASES["case_title"]))
    external_id = _clean_text(_pick(raw, _JUDGMENT_ALIASES["external_id"]))
    court_name = _clean_text(_pick(raw, _JUDGMENT_ALIASES["court_name"]))
    _require(title, "case_title")
    _require(external_id, "external_id")
    _require(court_name, "court_name")

    paragraphs = raw.get("paragraphs")
    if isinstance(paragraphs, list) and paragraphs and isinstance(paragraphs[0], dict):
        normalized_paragraphs = []
        for entry in paragraphs:
            body = _clean_text(entry.get("text") or entry.get("content"))
            if not body:
                continue
            normalized_paragraphs.append(
                {
                    "paragraph_number": _clean_text(
                        entry.get("paragraph_number") or entry.get("number")
                    ),
                    "text": body,
                    "metadata": entry.get("metadata")
                    if isinstance(entry.get("metadata"), dict)
                    else {},
                }
            )
    else:
        body_text = (
            raw.get("judgment_text")
            or raw.get("text")
            or raw.get("full_text")
            or raw.get("body")
            or ""
        )
        normalized_paragraphs = split_paragraphs(str(body_text))

    reported = raw.get("reported_citations") or raw.get("citations") or []

    return _drop_empty(
        {
            "source_code": source_code,
            "external_id": external_id,
            "case_title": title,
            "case_number": _clean_text(_pick(raw, _JUDGMENT_ALIASES["case_number"])),
            "neutral_citation": _clean_text(_pick(raw, _JUDGMENT_ALIASES["neutral_citation"])),
            "reported_citations": _as_list(reported),
            "court_name": court_name,
            "court_level": _clean_text(raw.get("court_level")) or court_level_for(court_name),
            "jurisdiction": jurisdiction,
            "decision_date": _iso(parse_date(_pick(raw, _JUDGMENT_ALIASES["decision_date"]))),
            "judges": _as_list(raw.get("judges") or raw.get("coram") or raw.get("bench")),
            "bench_strength": _as_int(_pick(raw, _JUDGMENT_ALIASES["bench_strength"])),
            "acts": _as_list(raw.get("acts")),
            "sections": _as_list(raw.get("sections")),
            "language": _clean_text(_pick(raw, _JUDGMENT_ALIASES["language"])) or "en",
            "source_url": _clean_text(_pick(raw, _JUDGMENT_ALIASES["source_url"])),
            "metadata": raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {},
            "paragraphs": normalized_paragraphs,
        }
    )


def build_manifest_item(payload: dict, *, kind: str, source_url: str) -> dict:
    """One manifest item with its `source_sha256` computed the way the engine
    computes it — `engine.canonical_sha256` over the payload. Computing it any
    other way makes the item fail the integrity check on ingest."""
    if kind not in {"statute", "judgment"}:
        raise NormalizationError(f"kind must be statute or judgment, got {kind!r}")
    if not source_url or not source_url.lower().startswith("https://"):
        raise NormalizationError(f"source_url must be an https URL, got {source_url!r}")
    return {
        "kind": kind,
        "source_url": source_url,
        "payload": payload,
        "source_sha256": engine.canonical_sha256(payload),
    }


def build_manifest(
    items: list[dict], *, source_label: str | None = None, metadata: dict | None = None
) -> dict:
    """Assemble validated items into a manifest carrying its own hash.

    `manifest_sha256` is computed over the manifest *without* that field, which
    is what the service re-computes and compares on ingest.
    """
    if not items:
        raise NormalizationError("a manifest needs at least one item")
    if len(items) > 5000:
        raise NormalizationError(
            f"a manifest holds at most 5000 items, got {len(items)}; split the batch"
        )
    manifest: dict = {
        "source_label": source_label,
        "items": items,
        "metadata": metadata or {},
    }
    manifest["manifest_sha256"] = engine.canonical_sha256(manifest)
    return manifest


def normalize_many(
    records: Iterable[dict],
    *,
    kind: str,
    source_code: str,
    source_url_field: str = "source_url",
    default_source_url: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """Normalize a batch, returning (items, rejects).

    Rejects are never silently dropped: each carries the index, the reason and
    enough of the record to find it in the source file. A run that imports 900
    of 1000 records without saying which 100 failed is not an import, it is a
    data-loss event.
    """
    items: list[dict] = []
    rejects: list[dict] = []
    for index, record in enumerate(records):
        try:
            if not isinstance(record, dict):
                raise NormalizationError(
                    f"record must be an object, got {type(record).__name__}"
                )
            payload = (
                normalize_statute(record, source_code=source_code)
                if kind == "statute"
                else normalize_judgment(record, source_code=source_code)
            )
            source_url = (
                _clean_text(record.get(source_url_field))
                or payload.get("source_url")
                or default_source_url
            )
            items.append(build_manifest_item(payload, kind=kind, source_url=source_url or ""))
        except NormalizationError as exc:
            rejects.append(
                {
                    "index": index,
                    "reason": str(exc),
                    "external_id": record.get("external_id") if isinstance(record, dict) else None,
                    "excerpt": str(record)[:200],
                }
            )
    return items, rejects
