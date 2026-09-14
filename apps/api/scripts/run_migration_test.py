#!/usr/bin/env python3
"""Alembic migration round-trip test.

Runs: upgrade head → downgrade previous → re-upgrade head → drift check.
Reports pass/fail with timing for each step.

Usage:
    python scripts/run_migration_test.py --output migration-test.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


def run_cmd(cmd: list[str], cwd: str | Path | None = None) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    result = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result.returncode, result.stdout, result.stderr


def get_current_head(cwd: str | Path) -> str | None:
    """Get the current Alembic head revision."""
    rc, stdout, _ = run_cmd(["python", "-m", "alembic", "heads"], cwd)
    if rc != 0:
        return None
    for line in stdout.strip().split("\n"):
        if line.strip() and not line.startswith("INFO"):
            return line.strip().split()[0]
    return None


def get_current_version(cwd: str | Path) -> str | None:
    """Get the current database version."""
    rc, stdout, _ = run_cmd(["python", "-m", "alembic", "current"], cwd)
    if rc != 0:
        return None
    for line in stdout.strip().split("\n"):
        if line.strip() and not line.startswith("INFO") and "(head)" not in line:
            return line.strip().split()[0]
    return None


def get_previous_head(cwd: str | Path, current_head: str) -> str | None:
    """Get the parent revision of the current head."""
    # Use alembic history to find the parent.
    rc, stdout, _ = run_cmd(["python", "-m", "alembic", "history", "--verbose"], cwd)
    if rc != 0:
        return None

    # Parse the history to find the parent of current_head.
    lines = stdout.strip().split("\n")
    prev = None
    for line in lines:
        line = line.strip()
        if not line or line.startswith("INFO"):
            continue
        # History format: "rev1 -> rev2, head"
        if "->" in line:
            parts = line.split("->")
            src = parts[0].strip().split(",")[0].strip()
            dst = parts[1].strip().split(",")[0].strip()
            if dst == current_head:
                return src
    return None


def run_migration_test(cwd: str | Path, output_path: Path | None = None) -> dict:
    """Run the full migration round-trip test."""
    result = {
        "steps": [],
        "passed": True,
        "errors": [],
    }

    # Step 1: Get current head
    step = {"name": "get_head", "passed": False}
    try:
        head = get_current_head(cwd)
        if not head:
            raise RuntimeError("Could not determine Alembic head")
        step["passed"] = True
        step["head"] = head
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
        result["passed"] = False
    finally:
        result["steps"].append(step)

    if not result["passed"]:
        return result

    head = step["head"]

    # Step 2: Get current version
    step = {"name": "get_version", "passed": False}
    try:
        version = get_current_version(cwd)
        step["passed"] = True
        step["version"] = version
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
        result["passed"] = False
    finally:
        result["steps"].append(step)

    # Step 3: Upgrade to head
    step = {"name": "upgrade_head", "passed": False}
    try:
        start = time.monotonic()
        rc, stdout, stderr = run_cmd(["python", "-m", "alembic", "upgrade", "head"], cwd)
        elapsed = time.monotonic() - start
        step["passed"] = rc == 0
        step["duration_ms"] = round(elapsed * 1000)
        if rc != 0:
            step["error"] = stderr or stdout
            result["errors"].append(f"upgrade_head failed: {stderr}")
            result["passed"] = False
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
        result["passed"] = False
    finally:
        result["steps"].append(step)

    if not result["passed"]:
        return result

    # Step 4: Get previous head for downgrade
    step = {"name": "get_previous_head", "passed": False}
    try:
        prev_head = get_previous_head(cwd, head)
        if not prev_head:
            # If we can't find previous, try downgrading to base.
            prev_head = "base"
        step["passed"] = True
        step["previous_head"] = prev_head
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
        result["passed"] = False
        prev_head = "base"
    finally:
        result["steps"].append(step)

    # Step 5: Downgrade to previous
    step = {"name": "downgrade_previous", "passed": False}
    try:
        start = time.monotonic()
        rc, stdout, stderr = run_cmd(
            ["python", "-m", "alembic", "downgrade", prev_head], cwd
        )
        elapsed = time.monotonic() - start
        step["passed"] = rc == 0
        step["duration_ms"] = round(elapsed * 1000)
        if rc != 0:
            step["error"] = stderr or stdout
            result["errors"].append(f"downgrade failed: {stderr}")
            result["passed"] = False
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
        result["passed"] = False
    finally:
        result["steps"].append(step)

    if not result["passed"]:
        return result

    # Step 6: Re-upgrade to head
    step = {"name": "reupgrade_head", "passed": False}
    try:
        start = time.monotonic()
        rc, stdout, stderr = run_cmd(["python", "-m", "alembic", "upgrade", "head"], cwd)
        elapsed = time.monotonic() - start
        step["passed"] = rc == 0
        step["duration_ms"] = round(elapsed * 1000)
        if rc != 0:
            step["error"] = stderr or stdout
            result["errors"].append(f"reupgrade failed: {stderr}")
            result["passed"] = False
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
        result["passed"] = False
    finally:
        result["steps"].append(step)

    if not result["passed"]:
        return result

    # Step 7: Drift check
    step = {"name": "drift_check", "passed": False}
    try:
        start = time.monotonic()
        rc, stdout, stderr = run_cmd(["python", "-m", "alembic", "check"], cwd)
        elapsed = time.monotonic() - start
        step["passed"] = rc == 0
        step["duration_ms"] = round(elapsed * 1000)
        if rc != 0:
            step["error"] = stderr or stdout
            result["errors"].append(f"drift check failed: {stderr}")
            result["passed"] = False
    except Exception as exc:
        step["error"] = str(exc)
        result["errors"].append(str(exc))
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
    parser = argparse.ArgumentParser(description="Run Alembic migration round-trip test")
    parser.add_argument("--output", default=None, help="Output JSON path")
    args = parser.parse_args()

    cwd = Path(__file__).parent.parent
    result = run_migration_test(cwd, Path(args.output) if args.output else None)

    # Print summary
    passed = result["passed"]
    steps_passed = sum(1 for s in result["steps"] if s["passed"])
    steps_total = len(result["steps"])

    print(f"\n{'='*60}")
    print(f"MIGRATION ROUND-TRIP TEST: {'PASSED' if passed else 'FAILED'}")
    print(f"{'='*60}")
    print(f"Steps: {steps_passed}/{steps_total} passed")
    for step in result["steps"]:
        status = "PASS" if step["passed"] else "FAIL"
        print(f"  [{status}] {step['name']}")
        if "duration_ms" in step:
            print(f"    duration: {step['duration_ms']}ms")
        if "error" in step:
            print(f"    error: {step['error'][:200]}")
    if result["errors"]:
        print(f"\nErrors:")
        for err in result["errors"]:
            print(f"  - {err[:200]}")
    print()

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
