# What needs you — 18 August 2026

Everything below is something I could not do from here: it needs a credential,
a purchase, a licensing decision, real data, or a judgment call that is yours.

Ordered by what blocks the most.

---

## 1. Commit six files that mix my work with yours — do this first

You asked me to commit only my own files, so I committed the files that are
purely mine (three commits: `36d7f98`, `9c20262`, `d04fa71`). Six more carry
**my edits sitting on top of your uncommitted work**, and I did not commit those
because doing so would have swept your in-progress files into my commit.

**`main.py` is now the most important of the six.** It carries the fix for an
unauthenticated data disclosure — `GET /api/v1/drafting` was returning another
firm's privileged draft title and matter title to a caller with no session.
Until you commit it, a fresh clone of this repo does not have that fix.

**The citator works right now.** All seven routes are live in your working tree
— I verified it. These files are on disk with my changes in them; committing is
about git history, not about whether the feature runs. Nothing is blocked.

| File | What I changed |
|---|---|
| `apps/api/app/main.py` | **Security fix**: `dependencies=[Depends(require_actor)]` on 41 v1 routers, so authentication is default-deny rather than per-handler. `security_router` and `portal_router` are deliberately excluded — bootstrap/login must be reachable, and the portal uses its own `portal_auth` credential. Also registers `citator_router`. |
| `apps/api/app/models/__init__.py` | Exported the citator models so `Base.metadata` sees the tables |
| `apps/api/app/services/drafting/verify.py` | Added `_check_authority_health` — flags drafts citing overruled/negative authorities |
| `apps/api/tests/test_route_registration.py` | Added the 7 citator routes to `EXPECTED_ROUTES` |
| `apps/web/lib/api.ts` | Added 6 citator client functions and their types |
| `apps/web/components/sidebar.tsx` | Added the Citator nav entry |

Also unrelated to the citator: I changed **17 assertions across 13 files** in
`app/tests/` from `== 288` to `== 290`. The two new citator tables move the
total. That guard is working as designed — it is meant to fail when the schema
changes.

**Why the security fix is not its own commit.** It is one hunk in `main.py`, a
file you already had uncommitted work in. Splitting it out would mean staging
part of a file you are still editing. The three tests that prove the fix *are*
committed (`d04fa71`), so if the fix is ever lost the suite says so loudly.

Review with `git diff <file>` and commit when you are happy.

---

## 2. Credentials and infrastructure

**Cloud credentials for staging.** `rc_ready` is still `false`, and it is
honest that it is. The RC campaign ran against a local production-shape
topology because there were no cloud credentials — no TLS hostname, no S3.
Until staging exists, backup/restore proof and representative load evidence
cannot be recorded. See `validation-evidence/phase4-rc-validation-campaign.md`.

**Word add-in hosting.** The manifest, task pane and 11 commands are built. To
distribute it you need HTTPS hosting for the task pane, a device-code flow to
replace the session bearer bridge for external users, and AppSource packaging.
All three are outside the repo.

**Court-data licensing.** Judge intelligence aggregates only your own recorded
rows. eCourts / SCC Online / Manupatra feeds are a commercial and licensing
decision, not a code gap. Nothing I can build changes that.

---

## 3. Tomorrow morning, when the data lands

**Step 1 — dry run, always first.**

```bash
python scripts/build_legal_manifest.py --input ~/dumps/YOURFILE.jsonl --kind judgment --source-code sci --dry-run
```

Read the reject report before writing anything. If a field alias is missing for
your source, add it to the tables at the top of
`app/services/legal_data/normalize.py` — that is the intended place.

**Step 2 — write the manifests.**

```bash
python scripts/build_legal_manifest.py --input ~/dumps/YOURFILE.jsonl --kind judgment --source-code sci --source-label "SCI 2024" --out /data/legal-imports/sci --reject-report ~/rejects.json
```

Exit `0` = everything normalized. Exit `3` = some rejected, manifests written
for the rest. Exit `4` = nothing usable.

**Step 3 — a decision only you can make.** Each record needs an HTTPS
`source_url` on a host the feed allowlists. If your dump has no per-record URL,
you must decide whether one canonical page legitimately covers the batch
(`--default-source-url`) or whether the records genuinely lack provenance. I
deliberately did not guess at this — provenance is the thing that makes the
corpus auditable.

**Step 4 — apply the migration to a real database.**

```bash
alembic upgrade head
```

Should reach `20260818_0050`. I verified the full chain round-trips on SQLite
and that `alembic check` is drift-clean, but the chain has still only been
applied to Postgres up to `0049` — `0050` is mine and has not touched Postgres.

---

## 4. Tune the citator against real judgments

This is the one that genuinely needs you and real text, and it is the largest
remaining risk in what I built today.

**The extraction patterns were calibrated against sentences I wrote myself.**
Real Indian judgment prose will phrase things my rules miss, and may phrase
things in ways my rules catch *wrongly*. I biased hard toward precision — a
missed treatment costs a search, a wrong `overruled` costs the argument — but
that is a design choice, not evidence.

The sequence:

1. Extract on a few hundred judgments: `POST /api/v1/citator/judgments/{id}/extract`
2. Open `/citator` in the app. The review queue is ordered by severity, so
   unreviewed `overruled` readings come first.
3. Confirm, correct or reject each. Rejections are remembered — the same
   misreading will not come back on the next run.
4. Where the corpus uses phrasing the rules miss, add a rule in
   `app/services/citator/extract.py`. The existing ones are the template.

Extraction is manual-only on purpose. Do not wire it into ingest until the
patterns have survived contact with real text.

---

## 5. Decisions I did not make for you

**Should extraction eventually run automatically on ingest?** You chose manual
for now, which I think is right until step 4 is done. Revisit after.

**Should a blocked draft ever be blocked?** You chose flag-never-block, and the
code does that. If you later want approval gated on acknowledging an overruled
citation, that is a small change in `verify.py` — but it means an unverified
machine reading could stall real work, which is why I would not do it before
step 4.

**The `work-review-ac9662` worktree is superseded** — everything in it is
either duplicated on `prod-hardening` or ported across. Safe to delete.

---

## What I verified, so you know what you are trusting

- API suite: **970 passed, 3 skipped** — full run, green.
- Web app: `tsc --noEmit` clean, `next build` compiled, `/citator` route present.
- Migration `0050`: upgrade → downgrade → upgrade round-trip on SQLite, and
  `alembic check` reports no drift.
- Generated manifests validated against the real `LegalDataManifest` schema
  with both hashes recomputed the way `ingest_manifest` recomputes them.
- Each citator and normalizer regression test was confirmed to **fail** with
  its fix reverted, so they are guards rather than assertions that happen to
  hold.

- **Run live in a browser.** Both servers up (API on 8010, web on 3000), signed
  in through the real login form, and walked the citator end to end: seeded a
  judgment that overrules another, ran extraction, saw the review queue render
  the evidence quote with its paragraph number and rule code, clicked
  **Confirm**, watched the `PATCH` return 200, and saw the counts move to
  3 confirmed / 0 awaiting. The lookup tab returned OVERRULED with the quoted
  sentence and "CONFIRMED BY PREVIEW OWNER". No console errors.
- **Unauthenticated access, on a live server** — not just in tests:
  `/api/v1/drafting`, `/api/v1/matters`, `/api/v1/procedure/hearings`,
  `/api/v1/citator/summary` and `/api/v1/contracts` all answer **401** with no
  session and 200 with one. `/health` and the `/api/v1/tools/*` calculators
  still answer 200, as intended.

## What I did not verify

- **No screenshot.** The browser pane was not displayed, so the page could not
  composite frames. Every check above is from the page's text and accessibility
  tree, which is stronger evidence of behaviour than an image but does not tell
  you whether it *looks* right.
- **Only the pages I opened.** Login, matters and citator were exercised. The
  other forty-odd routes in the sidebar were not.
- **One unexplained miss.** An earlier Confirm click produced no network request
  at all, on a tab whose page had loaded while the API was briefly down. On a
  clean load with both servers healthy the same click works every time. I could
  not reproduce the failure and cannot fully explain it, so it is recorded here
  rather than written off.
