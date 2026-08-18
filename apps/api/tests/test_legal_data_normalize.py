"""The normalizer must produce manifests the real pipeline accepts.

These tests assert against the actual schema and the actual hash function the
ingestion service uses, not a copy of them. If either changes, these fail —
which is the point: a normalizer that drifts from the pipeline produces files
that look right and are rejected on the morning the data lands.
"""
from __future__ import annotations

import pytest

from app.schemas.legal_data import LegalDataManifest
from app.schemas.research import JudgmentImportRequest, StatuteImportRequest
from app.services.legal_data import engine
from app.services.legal_data.normalize import (
    NormalizationError,
    build_manifest,
    court_level_for,
    normalize_judgment,
    normalize_many,
    normalize_statute,
    parse_date,
    split_paragraphs,
)


def test_statute_payload_validates_against_the_import_schema() -> None:
    raw = {
        "actId": "AC_1881_26",
        "actName": "The Negotiable Instruments Act, 1881",
        "actNumber": "26",
        "year": "1881",
        "enactmentDate": "09-12-1881",
        "Ministry": "Ministry of Finance",
        "url": "https://www.indiacode.nic.in/handle/123456789/2435",
        "sections": [
            {
                "sectionNumber": "138",
                "marginal_note": "Dishonour of cheque for insufficiency of funds",
                "sectionText": "Where any cheque drawn by a person...",
            },
            {"sectionNumber": "139", "sectionText": "It shall be presumed..."},
        ],
    }
    payload = normalize_statute(raw)
    model = StatuteImportRequest.model_validate(payload)

    assert model.external_id == "AC_1881_26"
    assert model.title_en == "The Negotiable Instruments Act, 1881"
    assert model.act_year == 1881
    assert model.enactment_date.isoformat() == "1881-12-09"
    assert [s.section_number for s in model.sections] == ["138", "139"]
    assert model.sections[0].heading_en.startswith("Dishonour of cheque")


def test_judgment_payload_validates_and_infers_court_level() -> None:
    raw = {
        "cnr": "SCIN010012342020",
        "case_name": "Ramesh Kumar v. State of Haryana",
        "court": "Supreme Court of India",
        "decided_on": "12 March 2021",
        "coram": "A. M. Khanwilkar and Dinesh Maheshwari",
        "citations": "(2021) 4 SCC 1; AIR 2021 SC 1234",
        "url": "https://main.sci.gov.in/supremecourt/2020/1234/1234_2020_Judgement.pdf",
        "judgment_text": (
            "1. This appeal arises out of the judgment of the High Court.\n\n"
            "2. The appellant contends that the cheque was issued as security.\n\n"
            "3. For the reasons recorded, the appeal is dismissed."
        ),
    }
    payload = normalize_judgment(raw, source_code="sci")
    model = JudgmentImportRequest.model_validate(payload)

    assert model.external_id == "SCIN010012342020"
    assert model.court_level.value == "supreme_court"
    assert model.decision_date.isoformat() == "2021-03-12"
    assert model.judges == ["A. M. Khanwilkar", "Dinesh Maheshwari"]
    assert model.reported_citations == ["(2021) 4 SCC 1", "AIR 2021 SC 1234"]
    assert [p.paragraph_number for p in model.paragraphs] == ["1", "2", "3"]
    assert model.paragraphs[1].text.startswith("The appellant contends")


def test_manifest_hashes_match_what_the_service_recomputes() -> None:
    """The service recomputes both hashes and rejects on mismatch. This is the
    test that decides whether tomorrow's import runs or fails at the gate."""
    records = [
        {
            "id": "SCIN01",
            "title": "A v. B",
            "court": "Supreme Court of India",
            "text": "1. The appeal is allowed.",
            "url": "https://main.sci.gov.in/one",
        }
    ]
    items, rejects = normalize_many(records, kind="judgment", source_code="sci")
    assert not rejects
    manifest = build_manifest(items, source_label="SCI daily orders")

    model = LegalDataManifest.model_validate(manifest)

    # Item hash: canonical_sha256 over the payload.
    assert model.items[0].source_sha256 == engine.canonical_sha256(model.items[0].payload)
    # Manifest hash: canonical_sha256 over the manifest without that field —
    # exactly how `ingest_manifest` recomputes it before comparing.
    recomputed = engine.canonical_sha256(model.model_dump(mode="json", exclude={"manifest_sha256"}))
    assert model.manifest_sha256 == recomputed


def test_rejects_name_the_reason_and_never_vanish() -> None:
    records = [
        {"id": "ok", "title": "A v. B", "court": "High Court of Delhi", "url": "https://hc/x"},
        {"title": "No id here", "court": "High Court of Delhi", "url": "https://hc/y"},
        {"id": "no-court", "title": "C v. D", "url": "https://hc/z"},
        {"id": "http-url", "title": "E v. F", "court": "High Court of Delhi", "url": "http://hc/w"},
        "not-an-object",
    ]
    items, rejects = normalize_many(records, kind="judgment", source_code="hc")

    assert len(items) == 1
    assert len(rejects) == 4
    assert len(items) + len(rejects) == len(records), "every record is accounted for"
    reasons = " | ".join(r["reason"] for r in rejects)
    assert "case_title" not in reasons  # the titled records failed for other causes
    assert "external_id" in reasons
    assert "court_name" in reasons
    assert "https" in reasons
    assert all("index" in reject for reject in rejects)


def test_unparseable_date_is_none_rather_than_a_guess() -> None:
    assert parse_date("not a date") is None
    assert parse_date("") is None
    assert parse_date("2021-03-12").isoformat() == "2021-03-12"
    assert parse_date("12/03/2021").isoformat() == "2021-03-12"


def test_unnumbered_paragraphs_are_marked_as_derived() -> None:
    paragraphs = split_paragraphs("First para with no number.\n\nSecond para.")
    assert [p["paragraph_number"] for p in paragraphs] == ["1", "2"]
    assert all(p["metadata"]["number_derived"] is True for p in paragraphs)

    numbered = split_paragraphs("4. Numbered para.\n\n5. Another one.")
    assert [p["paragraph_number"] for p in numbered] == ["4", "5"]
    assert all(p["metadata"]["number_derived"] is False for p in numbered)


@pytest.mark.parametrize(
    ("court", "level"),
    [
        ("Supreme Court of India", "supreme_court"),
        ("High Court of Judicature at Bombay", "high_court"),
        ("National Company Law Appellate Tribunal", "appellate_tribunal"),
        ("Motor Accident Claims Tribunal, Pune", "tribunal"),
        ("District and Sessions Court, Nagpur", "district_court"),
        ("Some Body Not Recognised", "other"),
    ],
)
def test_court_level_inference(court: str, level: str) -> None:
    assert court_level_for(court) == level


def test_empty_manifest_is_refused() -> None:
    with pytest.raises(NormalizationError):
        build_manifest([])
