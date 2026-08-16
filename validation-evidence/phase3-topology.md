# Phase 3 — Production topology hardening

Campaign: production-hardening (master prompt, 2026-08-16)
Branch: `prod-hardening`

## In-repo fixes (all committed)

### Container images pinned by digest

Fetched current digests from the Docker registry API (Docker Hub v2, read-only)
and pinned every mutable tag:

| Image | Old tag | Digest (2026-08-16) |
|---|---|---|
| python (API base) | `python:3.12-slim` | `sha256:dd29372629eeba2dd003fd9e9d35a5b8236c44727875a0364254b5127af88e65` |
| node (web base, 3 stages) | `node:22-alpine` | `sha256:c610fcdfb1d5b4740dd70c284ed3cb16bb857e0f7166196e36a5501df7a3aa32` |
| postgres | `postgres:17-alpine` | `sha256:18cfe3ef5e6815560c98237d6216d1e5119702fb0f3894c8785dd58b8bbe5d73` |
| minio | `minio/minio:latest` | `sha256:14cea493d9a34af32f524e538b8346cf79f3321eff8e708c1e2960462bd8936e` |
| minio/mc | `minio/mc:latest` | `sha256:a7fe349ef4bd8521fb8497f55c6042871b2ae640607cf99d9bede5e9bdf11727` |

Applied in `apps/api/Dockerfile.production`, `apps/web/Dockerfile` (all three
stages), `infrastructure/production/docker-compose.prod.yml` (compose defaults
remain overridable via `${POSTGRES_IMAGE}` etc., but only with an approved
digest, never a moving tag).

### render.yaml — production values

- `plan: free` → `starter` on both services (free instances sleep and
  cold-start, which breaks the approval-gate guarantee that a lawyer can
  always reach pending actions).
- `healthCheckPath: /api/v1/health/liveness` → `/health/live`. The health
  router is mounted at the root; `/api/v1/health/liveness` does not exist, so
  the old value would have failed Render's health checks.
- `FRONTEND_ORIGINS` placeholder → dashboard-set (`sync: false`): the real
  frontend URL is unknowable until first deploy, and a wrong value silently
  blocks every browser session via CORS.
- `NEXT_PUBLIC_API_URL` flagged to be verified post-deploy (baked into the web
  bundle at build time).

### Credential scan (gate requirement)

Scanned tracked files (excluding `vendor/`): `git grep` for Groq (`gsk_…`),
OpenRouter (`sk-or-v1-…`), Gemini (`AIza…`), AWS (`AKIA…`), private-key
headers, and long `SECRET_KEY=` values. **No credentials found in any tracked
file.** Only `.env.example` templates are tracked; `apps/api/.env` and
`apps/web/.env.local` are gitignored (`git check-ignore` confirms). The
provider keys remain in the untracked local `.env`, exactly where the run doc
puts them — nothing to stop-and-report.

## Probe / auth / CORS verification (run against real Postgres)

Started the API on `:18000` with production settings:
`DATABASE_URL=postgresql://jl@localhost:55432/jl_prod`,
`SECURITY_ENFORCE_AUTH=true`, `SECURITY_COOKIE_SECURE=true`,
`FRONTEND_ORIGINS=https://pilot.example.test`, `AI_ENABLED=false`.

| Check | Command | Result |
|---|---|---|
| Liveness | `GET /health/live` | **200** `{"status":"ok","service":"junior-lawyer-api",…}` |
| Readiness | `GET /health/ready` | **ready** — `database.ready=true` (real Postgres 16.14), `storage.ready=true` |
| Auth enforced | `GET /api/v1/matters` (no session) | **401** |
| CORS allowed origin | `Origin: https://pilot.example.test` | `access-control-allow-origin: https://pilot.example.test` + credentials |
| CORS disallowed origin | `Origin: https://evil.example.com` | no `access-control-allow-origin` header |
| Advisory-lock migrations | `python -m scripts.run_migrations` with `DATABASE_URL` set | clean no-op at head; `run_migrations.py` takes `pg_advisory_lock(621240024)` before alembic |
| Migrate is one-shot | compose `migrate` service | `command: run_migrations.py`; api/worker `depends_on: migrate: service_completed_successfully` |

## What this phase did NOT do (blocker, named precisely)

No deploy to a real staging hostname. This machine has Docker Desktop installed
but its daemon is not running, and there are no platform credentials (Render /
cloud / DNS / TLS) available in this session. Deploying the compose topology
(Caddy TLS for `APP_DOMAIN`, S3 via MinIO, probe verification against a public
hostname) requires those credentials and is blocked on the operator. All
in-repo hardening that could be verified without the platform is done and
verified above; the gate's "health probes green against the deployed staging
hostname" needs the actual host, which this environment cannot provide.

Verified locally instead: the exact probe endpoints the deploy check list
uses, auth enforcement, CORS restriction, and the advisory-lock migration
path — all against the same code that will run in the container.
