#!/usr/bin/env python3
"""Backup/restore drill script.

Creates a backup, restores into a fresh isolated SQLite, verifies integrity,
and reports metrics. Suitable for CI gates and operational verification.

Usage:
    python scripts/run_restore_drill.py --output drill-result.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4


def sha256_file(path: Path) -> str:
    """Compute SHA-256 of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def run_drill(db_path: str | Path, output_path: Path | None = None) -> dict:
    """Run the full backup/restore drill.

    Args:
        db_path: Path to the SQLite database to back up.
        output_path: Optional path to write the JSON result.

    Returns:
        Drill result dictionary.
    """
    db_path = Path(db_path)
    result = {
        "drill_id": str(uuid4()),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_db": str(db_path),
        "steps": [],
        "passed": True,
        "errors": [],
        "metrics": {},
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        backup_dir = Path(tmpdir) / "backup"
        restore_dir = Path(tmpdir) / "restore"
        backup_dir.mkdir()
        restore_dir.mkdir()

        # Step 1: Create backup
        step = {"name": "backup_create", "passed": False}
        try:
            start = time.monotonic()
            backup_path = backup_dir / "junior_lawyer.db"

            # Use SQLite backup API
            source = sqlite3.connect(str(db_path))
            dest = sqlite3.connect(str(backup_path))
            source.backup(dest)
            dest.close()
            source.close()

            elapsed = time.monotonic() - start
            step["passed"] = True
            step["duration_ms"] = round(elapsed * 1000)
            step["backup_size_bytes"] = backup_path.stat().st_size
            step["backup_sha256"] = sha256_file(backup_path)
            result["metrics"]["backup_duration_ms"] = step["duration_ms"]
            result["metrics"]["backup_size_bytes"] = step["backup_size_bytes"]
        except Exception as exc:
            step["error"] = str(exc)
            result["errors"].append(f"backup_create: {exc}")
            result["passed"] = False
        finally:
            result["steps"].append(step)

        # Step 2: Verify backup integrity
        step = {"name": "backup_verify", "passed": False}
        try:
            start = time.monotonic()
            conn = sqlite3.connect(str(backup_path))
            check = conn.execute("PRAGMA quick_check").fetchone()
            conn.close()
            elapsed = time.monotonic() - start

            step["passed"] = check[0] == "ok"
            step["duration_ms"] = round(elapsed * 1000)
            step["quick_check_result"] = check[0]
            if not step["passed"]:
                result["errors"].append(f"backup_verify: quick_check returned {check[0]}")
                result["passed"] = False
        except Exception as exc:
            step["error"] = str(exc)
            result["errors"].append(f"backup_verify: {exc}")
            result["passed"] = False
        finally:
            result["steps"].append(step)

        # Step 3: Restore into fresh SQLite
        step = {"name": "restore_into_fresh", "passed": False}
        try:
            start = time.monotonic()
            restore_path = restore_dir / "restored.db"

            source = sqlite3.connect(str(backup_path))
            dest = sqlite3.connect(str(restore_path))
            source.backup(dest)
            dest.close()
            source.close()

            elapsed = time.monotonic() - start
            step["passed"] = True
            step["duration_ms"] = round(elapsed * 1000)
            step["restore_size_bytes"] = restore_path.stat().st_size
            result["metrics"]["restore_duration_ms"] = step["duration_ms"]
        except Exception as exc:
            step["error"] = str(exc)
            result["errors"].append(f"restore_into_fresh: {exc}")
            result["passed"] = False
        finally:
            result["steps"].append(step)

        # Step 4: Verify restored database
        step = {"name": "restore_verify", "passed": False}
        try:
            start = time.monotonic()
            conn = sqlite3.connect(str(restore_path))

            # Quick check
            check = conn.execute("PRAGMA quick_check").fetchone()
            assert check[0] == "ok", f"quick_check failed: {check[0]}"

            # Count tables
            tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]

            # Integrity check
            integrity = conn.execute("PRAGMA integrity_check").fetchone()

            conn.close()
            elapsed = time.monotonic() - start

            step["passed"] = integrity[0] == "ok"
            step["duration_ms"] = round(elapsed * 1000)
            step["table_count"] = tables
            step["integrity_check"] = integrity[0]
            result["metrics"]["restored_table_count"] = tables
            if not step["passed"]:
                result["errors"].append(f"restore_verify: integrity_check returned {integrity[0]}")
                result["passed"] = False
        except Exception as exc:
            step["error"] = str(exc)
            result["errors"].append(f"restore_verify: {exc}")
            result["passed"] = False
        finally:
            result["steps"].append(step)

        # Step 5: Verify backup SHA-256 matches
        step = {"name": "sha256_match", "passed": False}
        try:
            original_sha = result["steps"][0].get("backup_sha256", "")
            restored_sha = sha256_file(restore_path)
            step["passed"] = original_sha == restored_sha
            step["original_sha256"] = original_sha
            step["restored_sha256"] = restored_sha
            if not step["passed"]:
                result["errors"].append("sha256_match: backup and restore SHA-256 mismatch")
                result["passed"] = False
        except Exception as exc:
            step["error"] = str(exc)
            result["errors"].append(f"sha256_match: {exc}")
            result["passed"] = False
        finally:
            result["steps"].append(step)

    # Write output
    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump(result, f, indent=2)

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run backup/restore drill")
    parser.add_argument(
        "--db-path",
        default="./junior_lawyer.db",
        help="Path to the SQLite database (default: ./junior_lawyer.db)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output path for JSON result",
    )
    args = parser.parse_args()

    if not Path(args.db_path).exists():
        print(f"ERROR: Database not found: {args.db_path}", file=sys.stderr)
        return 1

    result = run_drill(args.db_path, Path(args.output) if args.output else None)

    # Print summary
    passed = result["passed"]
    steps_passed = sum(1 for s in result["steps"] if s["passed"])
    steps_total = len(result["steps"])

    print(f"\n{'='*60}")
    print(f"BACKUP/RESTORE DRILL: {'PASSED' if passed else 'FAILED'}")
    print(f"{'='*60}")
    print(f"Steps: {steps_passed}/{steps_total} passed")
    for step in result["steps"]:
        status = "PASS" if step["passed"] else "FAIL"
        print(f"  [{status}] {step['name']}")
        if "duration_ms" in step:
            print(f"    duration: {step['duration_ms']}ms")
        if "table_count" in step:
            print(f"    tables: {step['table_count']}")
        if "error" in step:
            print(f"    error: {step['error']}")
    if result["errors"]:
        print(f"\nErrors:")
        for err in result["errors"]:
            print(f"  - {err}")
    print()

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
