"""Turn a raw corpus dump into manifests the legal-data pipeline accepts.

Reads JSON, JSONL or CSV, normalizes each record, batches the results into
manifests under the pipeline's 5000-item ceiling, and writes them where the
filesystem feed can pick them up. Nothing is fetched — this only transforms
files that already exist on disk.

Typical use, the morning a corpus lands:

    python scripts/build_legal_manifest.py \\
        --input ~/dumps/sci-2024.jsonl \\
        --kind judgment \\
        --source-code sci \\
        --source-label "Supreme Court 2024" \\
        --out /data/legal-imports/sci

Always run it once with --dry-run first. The reject report tells you whether
the dump is usable before anything reaches the feed.

Exit codes: 0 all records normalized; 3 some rejected (manifests still
written for the rest); 4 nothing usable; 2 bad invocation.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

# Allow running as a script from apps/api without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.legal_data.normalize import build_manifest, normalize_many  # noqa: E402

#: The pipeline caps a manifest at 5000 items. Batching below that keeps each
#: file independently retryable — one bad batch does not strand the rest.
DEFAULT_BATCH = 500


def read_records(path: Path) -> list[dict]:
    """Read JSON / JSONL / CSV into a list of dicts.

    A JSON file may be a bare list, or an object wrapping the list under a
    common key — both shapes appear in public dumps.
    """
    suffix = path.suffix.casefold()
    text = path.read_text(encoding="utf-8-sig")

    if suffix == ".csv":
        return list(csv.DictReader(text.splitlines()))

    if suffix in {".jsonl", ".ndjson"}:
        records = []
        for number, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{number}: invalid JSON on this line: {exc}") from exc
        return records

    try:
        loaded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path}: invalid JSON: {exc}") from exc
    if isinstance(loaded, list):
        return loaded
    if isinstance(loaded, dict):
        for key in ("items", "records", "results", "data", "judgments", "statutes", "acts"):
            value = loaded.get(key)
            if isinstance(value, list):
                return value
        return [loaded]
    raise SystemExit(f"{path}: expected a list or object, got {type(loaded).__name__}")


def gather_inputs(target: Path) -> list[Path]:
    if target.is_dir():
        paths = sorted(
            p
            for p in target.rglob("*")
            if p.suffix.casefold() in {".json", ".jsonl", ".ndjson", ".csv"}
        )
        if not paths:
            raise SystemExit(f"{target}: no .json/.jsonl/.csv files found")
        return paths
    if not target.exists():
        raise SystemExit(f"{target}: no such file or directory")
    return [target]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize a corpus dump into legal-data manifests.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", required=True, type=Path, help="File or directory to read")
    parser.add_argument("--kind", required=True, choices=("statute", "judgment"))
    parser.add_argument(
        "--source-code",
        required=True,
        help="Legal source code the payload belongs to, e.g. india_code or sci",
    )
    parser.add_argument("--out", type=Path, help="Directory to write manifests into")
    parser.add_argument("--source-label", default=None, help="Human label recorded on the run")
    parser.add_argument(
        "--source-url-field",
        default="source_url",
        help="Field carrying the record's HTTPS source URL (default: source_url)",
    )
    parser.add_argument(
        "--default-source-url",
        default=None,
        help="Fallback HTTPS URL for records with none. Use only when every record genuinely "
        "shares one canonical source page.",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be produced without writing anything",
    )
    parser.add_argument(
        "--reject-report",
        type=Path,
        default=None,
        help="Write the full reject list here as JSON",
    )
    args = parser.parse_args()

    # A Windows console defaults to a legacy codepage, and this report prints
    # both em dashes and — more importantly — case titles in Devanagari from
    # the reject excerpts. Without this the run dies on UnicodeEncodeError
    # partway through, after the manifests are already written.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover - non-standard stream
            pass

    if args.batch_size < 1 or args.batch_size > 5000:
        parser.error("--batch-size must be between 1 and 5000")
    if not args.dry_run and not args.out:
        parser.error("--out is required unless --dry-run is given")

    records: list[dict] = []
    for path in gather_inputs(args.input):
        found = read_records(path)
        print(f"read {len(found):>6} records from {path}")
        records.extend(found)

    if not records:
        print("no records found", file=sys.stderr)
        return 4

    items, rejects = normalize_many(
        records,
        kind=args.kind,
        source_code=args.source_code,
        source_url_field=args.source_url_field,
        default_source_url=args.default_source_url,
    )

    print()
    print(f"records read     : {len(records)}")
    print(f"normalized       : {len(items)}")
    print(f"rejected         : {len(rejects)}")

    if rejects:
        reasons: dict[str, int] = {}
        for reject in rejects:
            reasons[reject["reason"]] = reasons.get(reject["reason"], 0) + 1
        print("\nreject reasons:")
        for reason, count in sorted(reasons.items(), key=lambda kv: -kv[1]):
            print(f"  {count:>6}  {reason}")
        print("\nfirst few rejected records:")
        for reject in rejects[:5]:
            print(f"  #{reject['index']}: {reject['reason']} :: {reject['excerpt'][:100]}")

    if args.reject_report and rejects:
        args.reject_report.parent.mkdir(parents=True, exist_ok=True)
        args.reject_report.write_text(
            json.dumps(rejects, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nfull reject report: {args.reject_report}")

    if not items:
        print("\nnothing usable to write", file=sys.stderr)
        return 4

    batches = [items[i : i + args.batch_size] for i in range(0, len(items), args.batch_size)]
    print(f"\nmanifests        : {len(batches)} (batch size {args.batch_size})")

    if args.dry_run:
        print("\ndry run — nothing written")
        return 3 if rejects else 0

    args.out.mkdir(parents=True, exist_ok=True)
    for number, batch in enumerate(batches, start=1):
        manifest = build_manifest(
            batch,
            source_label=args.source_label,
            metadata={
                "generated_by": "build_legal_manifest.py",
                "kind": args.kind,
                "source_code": args.source_code,
                "batch": number,
                "batch_count": len(batches),
            },
        )
        target = args.out / f"{args.source_code}-{args.kind}-{number:04d}.json"
        target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  wrote {target}  ({len(batch)} items, sha {manifest['manifest_sha256'][:12]})")

    print(f"\ndone — {len(items)} items across {len(batches)} manifests in {args.out}")
    return 3 if rejects else 0


if __name__ == "__main__":
    raise SystemExit(main())
