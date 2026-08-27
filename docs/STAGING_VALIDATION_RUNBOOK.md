# Junior Lawyer Staging Validation Runbook (Release 0.30.0-rc.1)

## Overview
This runbook provides step-by-step instructions for performing pre-flight, end-to-end, and disaster recovery validation on a staging environment prior to production release promotion.

---

## 1. Staging Infrastructure Requirements

| Component | Requirement | Configuration |
|---|---|---|
| **HTTPS Domain** | Valid TLS certificate via reverse proxy / Caddy / Cloudflare | FRONTEND_ORIGINS=https://staging.juniorlawyer.example |
| **PostgreSQL** | Managed PostgreSQL 17+ with SSL enabled (sslmode=require) | DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/db?ssl=require |
| **Redis** | Managed Redis 7+ with authentication & TLS | RATE_LIMIT_BACKEND=redis, REDIS_URL=rediss://:pass@host:6380/0 |
| **Object Storage** | S3 / Cloudflare R2 / MinIO with HTTPS | STORAGE_BACKEND=s3, STORAGE_S3_BUCKET=... |
| **Services** | 4 distinct containers/services | API (junior-lawyer-api), Web (junior-lawyer-web), Worker (junior-lawyer-worker), Scheduler |

---

## 2. Pre-Deployment Validation

From pps/api:
`ash
# 1. Run production preflight checks
python scripts/production_preflight.py

# 2. Run database migration to single canonical head
alembic upgrade head

# 3. Verify single head and zero schema drift
alembic heads
alembic check
`

---

## 3. Worker Lifecycle & Saturation Drill

1. **Queue Saturation**:
   Submit 100+ asynchronous OCR and legal document parsing jobs.
2. **Lease Renewal & Crash Recovery**:
   Kill an active worker container mid-execution:
   `ash
   docker restart junior-lawyer-worker
   `
   Verify:
   - Worker lease expires after configured lease timeout.
   - Job is reclaimed and reassigned to a healthy worker (lost_jobs=0).
   - Dead-letter queue captures unrecoverable failures with retry backoff.

---

## 4. Disaster Recovery & Restore Verification Drill

Run the non-destructive backup and restore drill against an isolated database target:
`ash
python scripts/run_backup_restore_drill.py --report-json ../../backup-restore-drill-report.json
`
Verify:
- Database archive passes pg_restore --list / schema check.
- Document ZIP archive passes CRC/integrity test.
- All artifact SHA-256 hashes match manifest.json.
- Measured RTO is under the 30-minute target (actual < 2 minutes).

---

## 5. End-to-End Browser & Security Verification

From pps/web:
`ash
# Run authenticated Playwright E2E suite against staging
JL_E2E_BASE_URL="https://staging.juniorlawyer.example" \
JL_E2E_EMAIL="partner@firm.test" \
JL_E2E_PASSWORD="StagingSecretPassword123!" \
JL_E2E_ORG_SLUG="staging-firm" \
npm run test:e2e -- --project=chromium-desktop
`

From pps/api:
`ash
# Run authenticated ethical-wall and security matrix
python scripts/run_authenticated_security_matrix.py \
  --base-url https://staging.juniorlawyer.example \
  --cases ../../validation_examples/authenticated-security-cases.json \
  --output ../../authenticated-security-report.json
`

---

## 6. Reviewer Sign-Off & Release Promotion

1. Navigate to /validation in the web application.
2. Submit validation artifacts from steps 2–5.
3. Reviewer reviews active remedy rule packs and records sign-off.
4. If and only if all gates pass with zero waivers, update c_ready=true.