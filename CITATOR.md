# Citator — how later courts have treated a judgment

A citator answers one question: *can I still cite this?* Getting it wrong is
not a UX problem. A lawyer who relies on an authority the system called good
law, when a later bench overruled it, has a professional problem. Everything
below follows from that.

## What it records

`judgment_treatments` — one later court's treatment of one earlier judgment,
anchored to the citation occurrence it was read from:

| Treatment | Meaning |
|---|---|
| `followed`, `approved`, `relied_on` | Positive — the later court adopted it |
| `cited`, `explained` | Neutral — mentioned, or its scope clarified |
| `distinguished`, `doubted`, `not_followed` | Negative — standing weakened |
| `overruled` | Destroyed as authority |

Every row carries the paragraph number and the **sentence quoted verbatim**, so
a lawyer reads what the court actually wrote rather than trusting a label. It
also records which pattern fired (`rule_code`), so a bad rule can be traced and
retired instead of guessed at.

`judgment_authority_status` is the rolled-up standing — a cache rebuilt from
those rows, never edited directly.

## The two rules that shape it

**A lawyer's judgment outranks the extractor, permanently.** A treatment a
lawyer verified is never silently rewritten by a later extraction run. One they
rejected is never re-derived — the rejection is remembered rather than the row
deleted, so the same misreading cannot come back on the next run.

**Silence is not approval.** A judgment nothing in the corpus has cited is
`unknown`, not `good`. Reporting an unexamined authority as healthy is the one
failure mode that would actively mislead, so the summary says "absence of
evidence, not a clean bill of health" in as many words.

One recorded overruling outweighs any number of later cases that followed it.
The followings stay recorded and visible; they just do not outvote it.

## Extraction is deliberately conservative

Missing a treatment costs a lawyer a search they would have done anyway.
Asserting a wrong one costs them the argument. So a pattern fires only on
phrasing that is unambiguous in Indian judgment prose, and everything else
stays `cited`, which claims nothing beyond "this case was mentioned".

Three guards:

- **Per-citation, not per-paragraph.** "We follow Sharma. Ramesh is
  distinguishable." gives Sharma `followed` and Ramesh `distinguished` — never
  both to both. Where a citation cannot be located in the paragraph at all, no
  treatment is recorded rather than inheriting a neighbour's.
- **Judicial subject required for reliance.** "Counsel relied on X" is argument,
  not treatment. Only the court relying counts.
- **Case names survive sentence splitting.** "Ramesh v. State" and
  "A. M. Khanwilkar, J." are not sentence boundaries. Splitting naively there
  puts the treatment phrase in a different sentence from the citation, which
  suppresses the match silently rather than failing loudly.

## Drafting integration

The Draft Trust Score flags a draft citing a damaged authority — `high` for
overruled and negative, `medium` for mixed treatment — with the evidence quote
and an explicit note when no lawyer has confirmed the reading.

It **never blocks**. The approval gate belongs to the lawyer, and an unverified
machine reading is not grounds for stopping a filing.

## API

```text
GET    /api/v1/citator/judgments/{judgment_id}/health       can I still cite this?
GET    /api/v1/citator/judgments/{judgment_id}/treatments   full history, newest first
POST   /api/v1/citator/judgments/{judgment_id}/extract      read treatments from a citing judgment
GET    /api/v1/citator/review                               queue, most consequential first
PATCH  /api/v1/citator/treatments/{treatment_id}/review     accept, correct or reject
POST   /api/v1/citator/treatments                           record treatment manually
GET    /api/v1/citator/summary                              coverage: derived vs confirmed
```

Extraction is **manual only** — it runs when called, not automatically on
ingest. That is deliberate while the patterns are untested against real
judgment text: a mis-tuned rule running across a whole corpus writes thousands
of rows before anyone looks at one.

## Tuning against real data

The patterns in `app/services/citator/extract.py` were calibrated against
constructed examples, not a real corpus. When judgments land, the honest
sequence is:

1. Run extraction on a few hundred judgments.
2. Read `GET /citator/review` — the queue is ordered by severity, so unreviewed
   `overruled` calls come first.
3. Reject the wrong ones. Rejections are recorded, so they do not recur.
4. Add rules for phrasing the corpus uses that the current set misses.

Precision is the thing to protect. Recall can be improved by adding rules;
a false `overruled` that reaches a lawyer cannot be undone as easily.
