# Open-source integration audit

Reference clones live in `vendor/reference/` (shallow, single-branch, no
history). They are third-party code for study and pattern-borrowing only —
nothing here is imported, packaged, or deployed. Delete `vendor/reference/`
to remove them entirely. They are untracked and will not enter a commit unless
explicitly staged.

| Clone | Project | License | Purpose here |
| --- | --- | --- | --- |
| `vendor/reference/opencontracts` | OpenContracts | MIT | Document intelligence, citations, extraction, MCP |
| `vendor/reference/judicex` | Judicex | Apache-2.0 | Evidence-grounded answers, confidence scoring, workflow packs |
| `vendor/reference/olaw` | Harvard OLAW | MIT | Tool-based research agent pattern |

Not cloned: LegalBench / Harvey BigLaw Bench (datasets, not software — they
seed the Indian evaluation suite, they do not enter the codebase), Docassemble
and FreeEed and Ally (different stacks; take patterns only), LexNLP /
ContraxSuite (AGPL — excluded for a commercial proprietary product without a
license review).

---

## Verdicts, mapped to our code

### 1. Judicex — adopt the confidence-scoring pattern (highest value per effort)

`judicex_memory_os/confidence.py` computes a single calibrated reliability
number in [0, 1] as a weighted blend of six signals — issue coverage, source
coverage per issue, claim retention, semantic verification, citation
conflicts, temporal freshness — and returns the breakdown so a dashboard can
show *why* a score is what it is.

Our equivalent today (`app/services/ai/verification.py`) produces a coarse
`passed / warnings / failed` status plus claim and citation counts. That is
correct but not scannable. **Integration:** add a composite confidence score
to the run's `verification_summary_json`, computed from signals we already
have (claim support ratio, citation resolution ratio, unverified-source
penalty, coverage of substantive claims). No migration, no new tables, one
pure function + tests. This is the roadmap's item 4 (filing-ready verification)
made demonstrable.

Also worth studying, not yet adopting:
- `workflow_packs/civil_matter_analysis.json` — JSON packs with *profiles*
  matched by terms, each profile carrying required items with `fact_terms` /
  `document_terms` and a suggestion. Our `ProcedurePack` (`BUILTIN_PACKS` in
  `app/services/procedure/catalog.py`) is the same idea but static per matter
  type. The profile-with-match-terms pattern is the mechanism for
  auto-selecting a pack from matter facts — a natural item 4 / item 6 input.
- `answer_contract.py` (claims retained vs. total) and `preflight.py` — good
  framing for the readiness checklist we do not have yet.

### 2. OpenContracts — borrow the relationship/citation layer, not the stack

The codebase is Django + GraphQL + Postgres + React + Celery — adopting it
whole would mean running a second platform beside our FastAPI API. Do not do
that. What maps to us:

- `opencontractserver/research/models.py` — `ResearchReport` persists a
  rendered Markdown report with footnote citations plus structured
  `findings` / `citations` / `tool_call_log` JSON. **This is the same shape as
  our `AIRun` + `AIRunClaim`/`AIRunCitation` + the new `tool_calls_json`** —
  we already record the same facts; the delta is rendering a final
  `report.md` with footnotes. Cheap to add at the agent layer (the
  hearing-note / attack-note steps already produce the text).
- `opencontractserver/annotations/models.py` — `Annotation` (with embedding)
  and `AnnotationLabel` over precise text coordinates. Our `DocumentPage`
  layer has page text but no exact-text annotation or label taxonomy. This is
  the missing piece for document-intelligence features and part of item 7
  (eDiscovery at scale). Pattern to borrow, not code.
- `opencontractserver/mcp/` — MCP server exposing corpuses, documents, text,
  annotations, relationships, search, threads. Our deterministic tools are not
  MCP-exposed. If we ever want an agent (or the Word plugin) to drive the
  platform over MCP, the tool list here is a good inventory to mirror.
- `opencontractserver/discovery/`, `enrichment/`, `pipeline/` — eDiscovery
  ingestion ideas. FreeEed-style bulk ingestion remains a bigger, separate
  decision (item 7).

### 3. Harvard OLAW — adopt the confirm-before-execute rule for external tools

`olaw/` implements tool-based RAG: the model proposes a search target and a
query, the UI asks the **user to confirm**, then the search runs and the
answer is grounded in the results.

Our new tool loop (`app/services/ai/service.py::_complete_with_tools`)
auto-executes any tool the model requests. That is safe for *internal
deterministic engines* (limitation, court fee, interest — pure arithmetic, no
side effects, no external calls). It is **not** safe by default for *external*
lookups (case lookup, corpus search, web sources). The rule to adopt: internal
engines auto-run; anything that hits an external source waits for lawyer
confirmation. This keeps our "deterministic-first, lawyer-approval" story
intact while the agent gets real autonomy on the arithmetic.

### What remains ours, no matter what

The India layer none of these replace: CNR/case lookup, eCourts/high-court
data, Indian statutes/gazettes, remedies and limitation and procedure engines,
bilingual Hindi/Hinglish, the deterministic tool registry, and the
`AWAITING_APPROVAL` agent gate. These are the product; open source only
accelerates the generic plumbing around them.

---

## Recommended order (tied to the roadmap)

Status: items 1 and 3 below are implemented and tested.

1. **Done** — Judicex-style composite confidence in `verification.py`
   (`confidence_score`; item 4, no schema change).
2. **Phase 1** — OpenContracts-style rendered report + structured citation
   log from the agent runs we already record (items 1 and 8).
3. **Done (mechanism)** — OLAW-style confirmation gate: `ToolSpec` now
   carries `requires_approval`; the tool loop holds such calls and never
   executes them (`awaiting_approval` on the run's `tool_calls_json`). The
   four built-in engines are internal arithmetic and stay auto-run; the flag
   is the policy switch for any future external tool (item 1 autonomy,
   safety-first).
4. **Phase 2** — profile-with-match-terms procedure packs from the Judicex
   workflow-pack schema (items 4 and 6).
5. **Later / separate decisions** — OpenContracts annotation/extraction layer
   and bulk eDiscovery ingestion (item 7), Docassemble-style guided filing
   interviews, Microsoft Ally-style Word add-in UX.

---

## Integration status (this session)

All three permissively-licensed codebases now have concrete features integrated
and tested; the two benchmark suites are wired in as evaluation seeds.

1. **Judicex — composite confidence** — done (`verification.py`).
2. **Judicex — profile-matched procedure packs** — done. `ProcedurePack` gained
   `match_terms_json` (migration 0037); `suggest_packs` scores packs against a
   matter's title, description and recorded facts and returns only packs that
   match, ranked by term count. Built-in packs seed as `ACTIVE`. Section 138
   NI Act pack added with Hindi/English terms. Tests: `tests/test_procedure_pack_suggest.py`.
3. **OpenContracts — rendered report** — done. New `app/services/ai/reporting.py`
   renders a Markdown report with a structured tool-call log and citation list
   from an `AIRun`; exposed at `GET /ai/runs/{run_id}/report`. Tests:
   `tests/test_ai_reporting.py`.
4. **OLAW — confirm-before-execute gate** — done (earlier session; `ToolSpec.requires_approval`).
5. **LegalBench / Harvey BigLaw Bench — Junior Lawyer Bench seeds** — done.
   `seed_benchmark_suite` (idempotent) seeds task families from both benchmarks
   adapted to Indian law (deadline arithmetic, neutral citations, case-query
   parsing, remedy rules, evidence classification, due-diligence shape,
   provenance coverage); every seed must pass the current deterministic engines
   or the bench fails. Tests: `tests/test_qa_benchmark.py`.

Remaining (decisions, not code): OpenContracts exact-text annotation layer and
bulk eDiscovery ingestion (item 7), Docassemble-style guided filing, Ally-style
Word add-in.
6. **Native-Indian benchmark data — done.** `scripts/fetch_benchmark_data.py`
   (allowlisted, license-guarded) downloads the Apache-2.0
   `GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA` dataset — QA on the new criminal
   codes (BNS/BNSS/BSA) where every answer cites `[Source: Section N, ACT]` —
   and builds `app/data/benchmarks/native_qa_slice.json` (360 grounding + 45
   reference cases, deterministic seed). New evaluator `statute_grounding`
   verifies an answer cites the exact section it is grounded in (hallucination
   control, deterministic). The seed suite now mixes US task families with
   native Indian cases; the must-pass test covers all of them. Refused for
   licensing: IL-TUR (CC-BY-NC), aalap (license unknown/gated), IndicLegalQA
   (Mendeley-restricted), RegLab housing_qa (US + CC-BY-SA). Provenance:
   `app/data/benchmarks/PROVENANCE.md`.
