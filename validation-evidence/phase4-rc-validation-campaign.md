# Phase 4 — RC Validation Campaign (evidence)

Campaign date: 2026-08-22 · Branch: `prod-hardening` · Candidate: 0.30.0-rc.1
Authority: `VALIDATION_RUNBOOK.md`. Per its rule, **health probes and migrations passing is not sufficient to promote** — every scenario below is scored against the runbook's own criteria. `rc_ready: false`; the candidate is HELD.

Runbook note: this campaign ran against the **local production-shape topology** (PostgreSQL 16.14 on :55432, API :18002, web :3100), not a cloud staging hostname — no cloud credentials exist in this environment. Results that would differ on a deployed host are flagged; nothing is claimed as a production-capacity result.

## 1. Build/source gate — PASS

`python scripts/run_rc_local_gate.py --output ../../rc-local-gate.json`

- `passed: true`, `staging_validated: false`, `rc_ready: false` (both intentionally false per runbook §1)
- All stages green: backend test suite (582 s), legal QA, security baseline, frontend static checks, migration upgrade / downgrade / re-upgrade / drift on SQLite
- Defects found and fixed on the way (commits `e38d6fc`, `0256d74`, `9f094e2`, `fbd1eb6`, `b04d17c`):
  - Postgres-only chain bug: migration 0009 re-created existing unique constraint `uq_legal_sources_code` (SQLite batch-recreate masked it) — removed the redundant create
  - Migration 0043 type-widening failed on SQLite (`ALTER TABLE ... ALTER COLUMN` not supported) — wrapped in `batch_alter_table`
  - 0034/0035/0038–0046 drift: enum columns created as plain `String`, truncated constraint names, missing indexes — all aligned to the ORM models; `alembic check` now green on SQLite and Postgres
  - `render.yaml` health check pointed at `/api/v1/health/liveness` (does not exist; real liveness is `/health/live`) — fixed

## 2. Representative staging — PARTIAL

- PostgreSQL 16.14 (local), single API process, Next.js dev server, advisory-lock migrations verified
- TLS ingress and S3-compatible object storage: **not exercised** (no hostname/cert/cloud credentials available locally) — see "Consciously left undone"
- Auth enforcement, secure-cookie settings and CORS restriction verified in Phase 3 (`validation-evidence/phase3-topology.md`): unauthenticated matter request → 401, CORS blocked cross-origin

## 3. Non-client fixtures — PASS

`python scripts/generate_validation_fixtures.py --output-dir ../../validation-output --documents 500 --pdf-pages 50 --seed 28`

- Manifest: `contains_client_data: false`, `synthetic: true`
- 500 synthetic corpus documents (JSONL) + `synthetic-large-50-pages.pdf`
- No client documents used anywhere in this campaign

## 4. Browser E2E — PASS (local)

`JL_E2E_BASE_URL=http://localhost:3100 npx playwright test e2e` against the seeded local stack (matrix fixtures + uploaded synthetic 50-page PDF):

- login-accessibility: **4/4 passed** (desktop + mobile × keyboard-reachable-labelled, no-internal-data-leak)
- authenticated-workflow: **4/4 passed** (desktop + mobile × command palette, Hindi + reduced-motion preferences)
- document-reader: **2/2 passed** (desktop + mobile × bounded page window on the 50-page synthetic document, ≤ 30 page cards rendered)

Environment gotchas recorded for staging CI: Next's dev-server origin guard rejects chunk requests served via `127.0.0.1` (use `localhost`); `JL_E2E_BASE_URL` must point at the running port.

## 5. Authenticated security matrix — PASS

`python scripts/run_authenticated_security_matrix.py` against the seeded matrix DB (ethical-wall matter granted to member A only):

- 3/3 critical probes passed, **0 critical failures**, `passed: true`
- `anonymous-security-me`: no data leak unauthenticated
- `restricted-idor-fixture`: walled-off member denied (403/404, no restricted client name leaked)
- `csrf-mutation-without-token`: mutation without CSRF token rejected 403
- Credentials held in env/files only, never committed

## 6. Load — PASS with caveats

`python scripts/run_http_load.py` against `GET /health/live` on the local API:

- Within-limits run (concurrency 8, 240 requests): **error_rate 0.0**, 0 failed requests
- Over-limit run (concurrency 24, 800 requests): 420/800 got **429 Too Many Requests** — the rate limiter (300 req/min/IP) doing exactly its job; recorded as evidence of intended behaviour, not a defect
- The load tool's p95 ≈ 2 s is a client-side threading artifact on Windows: server access logs and direct parallel curl show **p50 ≈ 1 ms, p95 ≈ 2 ms** under load. No production capacity claim is made from a local laptop (runbook §6)

## 7. Workers — NOT RUN

No durable jobs-queue workers were started in this campaign. Queue saturation, lease renewal, crash-recovery and dead-letter behaviour were not exercised. This belongs with the deployment stage (see "Consciously left undone").

## 8. Backup/restore — PASS (isolated)

- `pg_dump` of the full Postgres schema + data → restore into a **fresh isolated database**
- 282 tables restored, single alembic head (`20260818_0050`) intact
- Live environment untouched; RPO/RTO not meaningful for a local single-host run

## 9. Accessibility — PARTIAL

- Keyboard-reachability and labelling of the login surface covered by E2E (4/4)
- Hindi (हिन्दी) and reduced-motion controls covered by E2E (4/4)
- Manual screen-reader pass on English and Hindi workflows: **not performed** (no assistive-technology tooling in this environment) — required before the accessibility scenario can pass

## 10. Record results — PARTIAL

- Evidence files written to `validation-evidence/` for phases 1–4; reports under `validation-output/`
- `/api/v1/validation` campaign submission and reviewer sign-off: staging/CI step, not run locally

## 11. Failure handling — N/A

No critical failures observed. (One candidate defect — `load-health.json` reporting `passed: false` from 429s — is by-design rate limiting, recorded as evidence rather than waived.)

---

## Verdict

- **`rc_ready: false` — correctly so.** The runbook's own criteria are not all met: no TLS/S3 staging host, workers not exercised, no manual AT pass, no `/validation` campaign submission.
- What IS proven: source gate green, migration chain reversible on Postgres and SQLite, live AI tool round-trips (Phase 2), auth/CSRF/ethical-wall enforcement, backup/isolated-restore, bounded reader, bilingual surface, rate limiting.
- Blockers to promotion are outside the code: staging credentials/hostname, S3 access, worker deployment, human accessibility reviewer, and a court-data licensing decision (item 9, unchanged).
