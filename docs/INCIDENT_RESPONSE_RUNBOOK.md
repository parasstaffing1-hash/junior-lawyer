# Junior Lawyer Incident Response, Rollback & Secret Rotation Runbook

## 1. Severity Classification

| Level | Definition | Response SLA | Examples |
|---|---|---|---|
| **SEV-1 (Critical)** | Core service down, data corruption risk, auth bypass, ethical-wall breach | < 15 minutes | Database unreachable, 5xx > 5%, unauthenticated data leak |
| **SEV-2 (High)** | Degraded functionality, worker queue stall, remote AI outage | < 1 hour | Background workers offline, OCR failing, rate-limit service down |
| **SEV-3 (Medium)** | Minor feature failure, search index snapshot stale, UI styling bug | < 4 hours | Non-blocking citation link broken, export formatting warning |

---

## 2. Observability & Alerting Triggers

Junior Lawyer emits structured JSON logs with all passwords, tokens, cookies, and client PII redacted. All API requests include an X-Request-ID header propagated to background workers and audit logs.

### Key Monitoring Alerts:
- **5xx Error Rate**: sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m])) > 0.01 (Alert if > 1% over 5 min).
- **Readiness Failure**: /health/ready returns HTTP 503 for 2 consecutive checks.
- **Database Latency**: database_latency_ms > 200ms for 5 minutes.
- **Redis Connection**: Redis ping failure or checks["redis"]["ready"] == false.
- **Worker Lag / Heartbeat**: Worker heartbeat age > 120s or queue oldest job age > 300s.
- **Dead-Letter Queue**: Any non-zero count of dead-letter jobs.
- **Disk / S3 Storage**: Storage free space < 15%.

---

## 3. Secret Rotation Procedures

### A. Rotating Database Credentials (DATABASE_URL / POSTGRES_PASSWORD):
1. Provision new database user / password in PostgreSQL.
2. Update secret in secret manager / .env.production.
3. Restart junior-lawyer-api and junior-lawyer-worker containers.
4. Deprecate and drop previous database user after verifying connection.

### B. Rotating Redis Password (REDIS_PASSWORD / REDIS_URL):
1. Update equirepass in Redis configuration or cluster.
2. Update REDIS_PASSWORD / REDIS_URL in environment.
3. Restart API and Worker services.
4. Verify /health/ready returns HTTP 200 with Redis ready.

### C. Rotating Audit HMAC / Privacy Hash Keys:
1. Generate new 32+ byte cryptographic random secret (openssl rand -hex 32).
2. Update SECURITY_AUDIT_HMAC_KEY / SECURITY_PRIVACY_HASH_KEY.
3. Restart API services. Previous audit entries retain their recorded cryptographic signatures.

---

## 4. Rollback Procedure

If a deployed release displays unrecoverable regression:
1. **Container Image Rollback**:
   Update ender.yaml or docker-compose.prod.yml to the previously validated release tag / digest:
   `ash
   # Rollback to previous immutable release digest
   docker compose -f docker-compose.prod.yml up -d --no-deps api web worker
   `
2. **Database Migration Downgrade**:
   If the new release included schema migrations that must be reverted:
   `ash
   docker compose exec api alembic downgrade -1
   `
3. **Cache & Worker Eviction**:
   Flush stale job locks and restart workers:
   `ash
   docker compose restart worker
   `
4. **Verification**:
   Verify /health/ready returns HTTP 200 with status: ready.