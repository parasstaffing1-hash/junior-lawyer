# Native-Indian benchmark data — provenance

## Bundled slice: `native_qa_slice.json`

- **Dataset:** `GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA`
  (https://huggingface.co/datasets/GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA)
- **License:** Apache-2.0 — safe to ship in a commercial product.
- **Content:** question/answer pairs about India's three new criminal codes —
  Bharatiya Nyaya Sanhita (BNS 2023), Bharatiya Nagarik Suraksha Sanhita
  (BNSS 2023), Bharatiya Sakshya Adhiniyam (BSA 2023). Every answer ends with
  a `[Source: Section N, ACT]` grounding tag.
- **Slice:** 360 grounding cases (120 per act) + 45 reference-extraction cases
  (15 per act), sampled deterministically (RNG seed `20260815`).
- **Filter:** only rows whose answer self-citation resolves to the row's own
  section and act were kept. The source has a handful of noise rows (e.g. one
  BNS row cites s.98 against s.99; one BNSS row has a `sectionnumber` typo
  key) — excluded so the must-pass test measures the engines, not the dataset.
- **Regeneration:** `apps/api/scripts/fetch_benchmark_data.py` re-downloads
  from HuggingFace and rebuilds the slice. The raw JSONL sources are cached in
  `_source/` next to this file.
- **Measured capabilities:** `statute_grounding` (an answer must cite the
  exact section it is grounded in) and `language_normalization` (statute
  references resolve to canonical `section:N` from real question text).

## Datasets considered and refused (with reasons)

| Dataset | License | Why refused |
|---|---|---|
| `Exploration-Lab/IL-TUR` | CC-BY-NC-SA-4.0 | Research-only; cannot bundle in a commercial product |
| `opennyaiorg/aalap_instruction_dataset` | unknown / gated | License not clear on the hub at fetch time |
| `reglab/housing_qa` | CC-BY-SA-4.0 | US state housing law (not Indian); share-alike on redistribution |
| IndicLegalQA (Mendeley) | click-through / restricted | Download requires agreement; no permissive HF mirror at fetch time |

## Underlying law note

The BNS, BNSS and BSA are Acts of the Parliament of India — government works.
Indian court judgments are likewise reproducible under s.52(1)(q) of the
Copyright Act, 1957. The slice here is taken from the Apache-2.0 dataset
above; it does not rest on the refused datasets.
