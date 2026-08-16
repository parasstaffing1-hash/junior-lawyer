# Final Release Status

**Candidate:** `0.30.0-rc.1`  
**Database revision:** `20260815_0046`  
**Feature state:** Source-complete; production-hardening campaign executed 2026-08-16

## Source validation

The production-hardening campaign (commits `e38d6fc` → `0794a31` on `prod-hardening`) executed and passed every source-level gate on a real PostgreSQL 16.14 database and in-memory SQLite:

- backend regression tests (895 passed, 3 skipped);
- deterministic legal golden QA;
- security baseline;
- frontend TS/TSX static syntax/transpile gate;
- full Alembic upgrade to `20260815_0046` (single head, 282 tables);
- downgrade through `20260815_0038` and re-upgrade to head (round-trip);
- Alembic schema-drift check (green on SQLite and Postgres after migration realignment).

Live AI verification (Phase 2), topology hardening (Phase 3) and the honestly scored RC campaign (Phase 4) are recorded in `validation-evidence/phase1-migrations.md`, `phase2-live-ai.md`, `phase3-topology.md` and `phase4-rc-validation-campaign.md`. `rc_ready` remains `false`; pilot-ready is not claimed until the campaign repeats against a deployed staging hostname with workers, a human accessibility pass and `/validation` sign-off.

## What remains deployment-specific

Production readiness must be assessed on the target firm's representative staging environment. Source validation cannot prove live court-source availability, provider credentials, real PostgreSQL/S3 throughput, browser/device accessibility, recovery objectives, or the substantive completeness of jurisdiction-specific remedy packs.

## Feature freeze

Major feature development should stop here until a controlled lawyer pilot has completed. During pilot, changes should normally be limited to defects, security fixes, verified legal-data corrections, integration corrections, accessibility issues, and measured performance improvements.
