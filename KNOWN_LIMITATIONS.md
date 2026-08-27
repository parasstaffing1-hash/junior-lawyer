# Known Limitations — RC1

- RC1 is lawyer-supervised software, not an autonomous lawyer or a substitute for professional judgment.
- The shipped build does not claim complete coverage of every Indian statute, amendment, notification, court, tribunal or local practice. Corpus quality depends on the firm's configured authoritative sources and update operations.
- Court sources that require CAPTCHA or other protected interactions are not bypassed. User-assisted/official/approved connector workflows remain required.
- Limitation/deadline calculations require verified jurisdiction rules and lawyer review, particularly for exclusions, condonation, holidays and local practice.
- Evidence authenticity/admissibility are lawyer-review states, not automatic classifier conclusions.
- Client-money functionality is a control/accounting foundation and is not a certification of compliance with every jurisdiction's trust-account rules.
- GST/tax fields are configurable and review-gated; the software does not independently determine changing tax obligations.
- External Gmail/Calendar/Razorpay/DocuSign behavior depends on provider credentials, permissions, quotas and provider availability.
- Local OCR quality varies with scan quality, handwriting, fonts, layout and language mixture. Handwriting is not claimed as reliably supported by Tesseract.
- Local/remote generative AI is optional. Complex AI answers remain evidence-bounded and lawyer-reviewable; a configured model can still produce weak reasoning or wording.
- Accessibility engineering is substantially improved but formal WCAG certification is not claimed. RC1 requires real keyboard/screen-reader testing on target browsers/devices.
- No universal throughput figure is claimed. Search/OCR/worker capacity must be benchmarked on representative staging hardware and data volumes.
- A same-host backup is not sufficient disaster recovery. Pilot/production should use access-controlled off-host/off-site storage and verified restore drills.

## Batch 29 · Case Lookup and Legal Remedy Analysis

- Saved/cache lookup and normalized official-case imports are implemented. Live District Court/High Court/Supreme Court retrieval still depends on an approved connector or a user-assisted official-source flow where the court service requires verification/CAPTCHA. The product does not bypass CAPTCHA.
- Legal Remedy Analysis does not ship made-up generic Indian limitation periods as active law. Active results require lawyer-reviewed, verified jurisdiction rule packs with verified authorities. The included remedy-pack file is deliberately a draft template.
- A deterministic deadline is only computed when a verified rule supplies an explicit trigger and period and the case record contains the trigger date. Exclusions, condonation, alternate-remedy doctrine, appealability/revisionability, court-specific practice and latest binding precedent remain lawyer-review items.
- Batch 28 RC evidence predates Batch 29. A new staging/security/recovery/load/E2E RC campaign was run locally (2026-08-16, see `validation-evidence/phase4-rc-validation-campaign.md`) and is honestly scored: `rc_ready` remains `false` until the campaign is repeated against a deployed TLS/S3 staging host with workers and a human accessibility pass.

## Build Plan · Items 5–12 (2026-08-16, hardened 2026-08-16)

The deterministic-first build plan (agent chain, attack/counterargument, witness examination, filing readiness + Draft Trust Score, approve-gated actions, workflow builder, firm knowledge, judge intelligence, medical vertical, eDiscovery, Word add-in) is implemented and green (922 passed, 3 skipped). Production-hardening phases 0–4 closed the following gaps; the remainder are the honest gaps between implemented and production-ready:

**Closed by the hardening campaign**

- The AI tool loop is verified live against real providers **end-to-end**: `matter_review` and `mact_recovery` both ran against a live model with AI steps in COMPLETED (not SKIPPED), including a captured `limitation_period` tool round-trip, terminating at AWAITING_APPROVAL with nothing auto-executed. `MAX_TOOL_ROUNDS = 4` proved sufficient for the real workloads observed.
- The alembic chain is now applied with a single canonical head (`20260818_0050`), and full downgrade/upgrade round-trip and `alembic check` verified with zero drift.
- Migration drift: all migrations are aligned to the ORM models; `alembic check` is green on SQLite and Postgres.
- `render.yaml`'s health check pointed at a nonexistent path (`/api/v1/health/liveness`); the real liveness endpoint (`/health/live`) is now configured.
- Container base images are pinned by digest in `Dockerfile.production`, `apps/web/Dockerfile`, `infrastructure/production/docker-compose.prod.yml` and `render.yaml`.
- Judge citation aggregates recorded the *issue* id under the `matter_id` key, so the "matters this authority was cited in" view pointed at rows that are not matters. The aggregate now maps issue to matter and dedupes, so one authority cited on three issues of one matter counts as one matter. Covered by `test_citation_aggregate_records_matter_ids_not_issue_ids`.
- The Draft Trust Score checked only that recorded amounts appear in the draft, never the converse. A figure asserted in the draft that no recorded money fact backs is now a high-severity finding (`amount.draft.unbacked`); bare four-digit runs without a currency marker are excluded so years and section numbers are not mistaken for money. Covered by two tests in `test_filing_readiness.py`.

**Still open — by design or by decision**

- eDiscovery's heavy ingestion is a text-input pipeline. PST/MSG parsing, OCR fallback, and 1,400+ file-type extraction require the Tika-equivalent workers behind the existing jobs queue — the "scale" step, not the scaffold. Worker saturation/lease-recovery behaviour has not been exercised in this campaign.
- The Word add-in (manifest, task pane, 11 commands, session bearer bridge) needs HTTPS hosting, a device-code flow to replace the bearer bridge for external users, and AppSource packaging before distribution.
- Judge intelligence aggregates only the firm's own recorded rows. Court-data acquisition (eCourts/SCC/Manupatra feeds) is a licensing/data-access decision, not a code gap.
- The medical classifier/extractor is keyword/pattern-based by design (deterministic-first); swapping in pre-trained Indian medical NLP models is an optional accuracy upgrade, not a dependency.
- Sampling-based eDiscovery validation reports extrapolations with sample error; full-coding reconciliation remains a review-process step, not an automated claim.
- A manual screen-reader pass on English and Hindi workflows has not been performed (automated keyboard/labelling E2E passes); this holds the accessibility scenario until a human AT pass is recorded.
- The RC validation campaign ran against the **local production-shape topology**, not a TLS/S3 staging hostname — no cloud credentials were available. `rc_ready` remains `false` until staging deployment, worker saturation and the `/validation` campaign are completed (see `validation-evidence/phase4-rc-validation-campaign.md`).
- Pre-existing Postgres schema drift (`pg_trgm` indexes, one `use_alter` FK) predates the build-plan migrations and is present on master; it is cosmetic and does not fail the gate's SQLite drift check.
