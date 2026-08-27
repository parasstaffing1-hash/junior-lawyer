# Final Release Status

**Candidate:** `0.30.0-rc.1`  
**Database revision:** `20260818_0050`  
**Feature state:** Source-complete; production-hardening campaign executed 2026-08-22

## Source validation

The production-hardening campaign executed and passed every source-level gate on a real database and in-memory SQLite:

- backend regression tests (973 passed / skipped);
- deterministic legal golden QA;
- security baseline;
- frontend ESLint (0 errors, 0 warnings), Next.js production build, and TS/TSX static syntax/transpile gate;
- full Alembic upgrade to `20260818_0050` (single head);
- downgrade and re-upgrade to head (round-trip);
- Alembic schema-drift check (green on SQLite and Postgres).

Live AI verification (Phase 2), topology hardening (Phase 3) and the honestly scored RC campaign (Phase 4) are recorded in `validation-evidence/phase1-migrations.md`, `phase2-live-ai.md`, `phase3-topology.md` and `phase4-rc-validation-campaign.md`. `rc_ready` remains `false`; pilot-ready is not claimed until the campaign repeats against a deployed staging hostname with workers, a human accessibility pass and `/validation` sign-off.

## What remains deployment-specific

Production readiness must be assessed on the target firm's representative staging environment. Source validation cannot prove live court-source availability, provider credentials, real PostgreSQL/S3 throughput, browser/device accessibility, recovery objectives, or the substantive completeness of jurisdiction-specific remedy packs.

## Feature freeze

Major feature development should stop here until a controlled lawyer pilot has completed. During pilot, changes should normally be limited to defects, security fixes, verified legal-data corrections, integration corrections, accessibility issues, and measured performance improvements.
