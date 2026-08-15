"""Regenerate the native-Indian benchmark slice bundled in app/data/benchmarks/.

Source: GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA (Apache-2.0) — question/answer pairs
about India's three new criminal codes (BNS, BNSS, BSA), where every answer
carries a ``[Source: Section N, ACT]`` grounding tag.

Only datasets on the allowlist below may be bundled. Datasets under
non-commercial licenses (e.g. IL-TUR, CC-BY-NC) or with unknown/gated licenses
(aalap) are deliberately refused: this repo is a commercial product, and the
bench must be safe to ship with.

The slice is deterministic (fixed RNG seed) so regenerating it on the same
dataset revision reproduces the same cases. Rows that do not ground to their
own section are excluded as dataset noise rather than engine failures — the
must-pass test enforces that every seeded case passes today.

Usage:
    python scripts/fetch_benchmark_data.py
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import urllib.request
from datetime import date, timezone
from pathlib import Path

ALLOWLIST = {
    # dataset id -> (license, url)
    "GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA": ("Apache-2.0", "https://huggingface.co/datasets/GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA"),
}
REFUSED_WITH_REASON = {
    "Exploration-Lab/IL-TUR": "CC-BY-NC-SA-4.0 (research only; cannot ship in a commercial product)",
    "opennyaiorg/aalap_instruction_dataset": "license unknown/gated on the hub at fetch time",
    "reglab/housing_qa": "US state housing law, not Indian; CC-BY-SA would require SA on redistribution",
}

ACTS = ["bns", "bnss", "bsa"]
FILES = {act: f"{act}_legal_qa.jsonl" for act in ACTS}
SLICE_PATH = Path(__file__).resolve().parents[1] / "app" / "data" / "benchmarks" / "native_qa_slice.json"
PER_ACT_GROUNDING = 120
PER_ACT_REFERENCES = 15
RNG_SEED = 20260815

# The dataset's answer template: "... [Source: Section 2(1), BNSS 2023]"
_SECTION_PATTERN = re.compile(r"Source:\s*Section\s+([0-9]+(?:\([^)\]]+\))*)", re.I)
_ACT_PATTERN = re.compile(r"\b(BNS|BNSS|BSA)\b")


def _fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "junior-lawyer-bench/0.1"})
    raw = urllib.request.urlopen(request, timeout=180).read()
    return raw.decode("utf-8-sig")  # bsa ships with a UTF-8 BOM; utf-8-sig tolerates both


def _load_rows(act: str, workdir: Path) -> list[dict]:
    text = _fetch(f"https://huggingface.co/datasets/{ALLOWLIST_KEY}/resolve/main/{FILES[act]}")
    (workdir / FILES[act]).write_text(text, encoding="utf-8")
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    for row in rows:
        if "sectionnumber" in row and "section_number" not in row:
            row["section_number"] = row["sectionnumber"]  # one row in bnss has a typo key
    return rows


def _norm_section(value) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _grounding(rows: list[dict]) -> list[dict]:
    """Rows whose answer self-citation matches the row's own section and act."""
    good = []
    for row in rows:
        tail = row["answer"][-120:]
        section_match = _SECTION_PATTERN.search(tail)
        if not section_match:
            continue
        if _norm_section(section_match.group(1)) != _norm_section(row["section_number"]):
            continue
        act_match = _ACT_PATTERN.search(tail)
        if not act_match or act_match.group(1) not in row["act"].upper():
            continue
        good.append(row)
    return good


def _reference_cases(rows: list[dict], rng: random.Random) -> list[dict]:
    """Questions where extract_legal_references resolves to the row's section."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.services.language.normalizer import extract_legal_references  # noqa: PLC0415

    candidates = []
    for row in rows:
        canonical = [ref.canonical for ref in extract_legal_references(row["question"])]
        expected = f"section:{_norm_section(row['section_number'])}"
        if canonical and expected in canonical:
            candidates.append({"question": row["question"], "section": expected, "act": row["act"]})
    rng.shuffle(candidates)
    return candidates[:PER_ACT_REFERENCES]


def main() -> int:
    global ALLOWLIST_KEY
    (ALLOWLIST_KEY,) = ALLOWLIST  # single allowed dataset
    workdir = SLICE_PATH.parent / "_source"
    workdir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(RNG_SEED)
    grounding_cases: list[dict] = []
    reference_cases: list[dict] = []
    act_breakdown: dict[str, int] = {}
    total = 0
    for act in ACTS:
        rows = _load_rows(act, workdir)
        good = _grounding(rows)
        rng.shuffle(good)
        chosen = good[:PER_ACT_GROUNDING]
        grounding_cases.extend(
            {
                "act": row["act"],
                "section_number": row["section_number"],
                "section_title": row["section_title"],
                "question": row["question"],
                "answer": row["answer"],
                "question_type": row["question_type"],
            }
            for row in chosen
        )
        refs = _reference_cases(rows, rng)
        reference_cases.extend(refs)
        act_breakdown[act] = len(chosen)
        total += len(rows)
        print(f"{act}: {len(rows)} rows, {len(good)} ground cleanly, {len(chosen)} sampled, {len(refs)} reference cases")

    payload = {
        "dataset": ALLOWLIST_KEY,
        "license": ALLOWLIST[ALLOWLIST_KEY][0],
        "source_url": ALLOWLIST[ALLOWLIST_KEY][1],
        "fetched": date.today().isoformat(),
        "generator": "scripts/fetch_benchmark_data.py",
        "rng_seed": RNG_SEED,
        "filter": "rows whose answer [Source: Section N, ACT] matches their own section and act; sampled deterministically",
        "total_source_rows": total,
        "act_breakdown": act_breakdown,
        "rows": grounding_cases,
        "reference_cases": reference_cases,
    }
    SLICE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {SLICE_PATH} ({len(grounding_cases)} grounding + {len(reference_cases)} reference cases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
