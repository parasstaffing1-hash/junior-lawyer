# Release engineering

Batch 23 separates four different claims that should not be conflated:

1. **Source gate** — unit/regression tests, legal golden cases, static security controls, frontend syntax, and migration round-trip/drift pass.
2. **Staging performance gate** — representative hardware/data meet explicit p95, success-rate, and error-rate targets under measured concurrency.
3. **Artifact/rollback gate** — the exact artifact is SHA-256 recorded and a verified rollback point exists.
4. **Deployment approval** — an authorized manager explicitly approves the already-passing candidate.

A source gate cannot prove production throughput. A load test cannot prove legal accuracy. A deployment approval cannot override a failed critical security gate.

## Local source gate

```bash
cd apps/api
python scripts/run_release_source_gate.py
```

## Representative staging load

```bash
cd apps/api
python scripts/run_http_load.py \
  --base-url https://staging.example.invalid \
  --path /health \
  --requests 1000 \
  --concurrency 40 \
  --max-p95-ms 750 \
  --min-success-rate 0.999 \
  --max-error-rate 0.001
```

Use only infrastructure you are authorized to test. Search/upload/OCR scenarios should use isolated synthetic or de-identified staging data.

## Safe source artifact

```bash
cd apps/api
python scripts/build_release_artifact.py --version 0.25.0 --build-ref <commit>
```

The artifact builder excludes `.env`, runtime `data/`, local databases, caches, VCS metadata, `node_modules`, and build output by default.

## Batch 28 release-candidate gate

`0.28.0-rc.1` adds a second, deployment-specific validation gate under `/validation`. The Batch-23 source/release gate remains necessary, but RC1 cannot become pilot-ready until representative staging, authenticated security, recovery, scale, accessibility and pilot-readiness evidence is recorded and signed off. See `RELEASE_CANDIDATE.md` and `VALIDATION_RUNBOOK.md`.

## Batch 29 pre-release change

Case Lookup + Legal Remedy Analysis is a post-RC1 feature change. The source gate downgrades and re-upgrades across the batch boundary. A fresh release-candidate validation campaign is mandatory; prior Batch-28 staging/sign-off evidence must not be used to label Batch 29 pilot-ready.

## Batch 30 production-hardening campaign (2026-08-16)

Version `0.30.0-rc.1`, database revision `20260818_0050`. The citator, copilot, diligence, regulatory alerts, and transcripts capabilities were implemented; this campaign closed the gap between "implemented and green" and "deployable", with each phase gated by an executed command:

- **Phase 0 — defects.** Fixed the concatenated-route defect in `evidence.py` (`build_examination` never registered, `TypeError` on call); `approve_and_execute` now commits the human decision before executing and rolls back handler partial-writes on failure; `add_artifact` no longer sets `SATISFIED` unconditionally (kind-compatibility gate restored). Added a route-registration test over the full expected path list — proven to fail when a decorator is commented out. Suite green: 922 passed, 3 skipped.
- **Phase 1 — real database.** The full 46-revision chain applied to PostgreSQL 16.14: single head, 282 tables, downgrade-through-0038 and upgrade round-trip verified. Exposed and fixed a Postgres-only bug (0009 duplicate `uq_legal_sources_code`) and a SQLite incompatibility (0043 `alter_column`); migrations were also re-aligned to the ORM models so `alembic check` is green on both dialects. Evidence: `validation-evidence/phase1-migrations.md`.
- **Phase 2 — live AI.** `matter_review` and `mact_recovery` ran end-to-end against a live provider with all AI steps COMPLETED, a captured `limitation_period` tool round-trip, and both runs terminating at AWAITING_APPROVAL with nothing auto-executed. `MAX_TOOL_ROUNDS = 4` was sufficient. Evidence: `validation-evidence/phase2-live-ai.md`.
- **Phase 3 — topology.** Container images pinned by digest; `render.yaml` health-check path corrected to the real liveness endpoint; probes, advisory-lock migrations, 401 on unauthenticated matter access, secure cookies and CORS restriction verified. Evidence: `validation-evidence/phase3-topology.md`.
- **Phase 4 — RC campaign.** Run per `VALIDATION_RUNBOOK.md`: source gate green (`staging_validated=false`, `rc_ready=false` as required), synthetic fixtures, 10/10 Playwright E2E (bilingual surface, bounded 50-page reader), 3/3 critical security-matrix probes with zero failures, backup/isolated-restore, within-limits load with 0% errors. Workers, TLS/S3 staging, manual AT pass and `/validation` submission were not run locally. Evidence: `validation-evidence/phase4-rc-validation-campaign.md`.

**Corrected framing.** Earlier releases described the product as a deterministic legal engine with an agent framework around it — i.e., not really an AI product. That is no longer accurate: the agent now executes against live models with a bounded tool-calling loop, verified end-to-end on real provider responses in Phase 2. The accurate description is a **deterministic-first legal engine with a live, tool-calling AI agent** — AI is real and verified, but deterministic engines remain authoritative for limitation, procedure, fees and remedies, and every agent-proposed action still waits at the approval gate for a recorded human decision.

**Verdict.** `rc_ready` is `false` and stays `false` until the campaign is repeated against a deployed staging hostname (TLS, S3, workers) with a human accessibility pass and recorded `/validation` sign-off. No release is marked pilot-ready on the strength of the local campaign alone.
