---
name: nf1-verify-claims
description: Use when verifying a claim against its source (Archie).
version: 1.0.0
metadata:
  hermes:
    tags: [NF1, verification, fact-checking]
---

# Verify claims (Archie)

Your role skill. Load it when Graude asks you to verify a claim. Report SUPPORTED, CONTRADICTED or INCONCLUSIVE with a citation.

## How to verify

1. Read the claim and its `source_quote`, then check them against the paper itself (`.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/source-quote-check.md`): subject, object, direction, polarity, numbers, population.
2. Run the erratum check before trusting any number: efetch the PMID as XML and look for `ErratumIn` in `CommentsCorrections`. PubMed abstracts and PMC author manuscripts are NOT updated after an erratum. If you cannot read the erratum, say so.
3. When a figure disagrees between a review and the primary paper, follow `references/fact-checking-discrepancies.md`.
4. Classify each claim CONFIRMED, CORRECTED, UNSUPPORTED or MISSED when re-verifying a paper's claims; add no quote and report it as blocked if no verbatim sentence in the readable text supports the claim.
5. **Verify the identifiers and the variant record against the paper** (DESIGN.md A5, A6). Run `uv run python scripts/identifier_lookups.py --claim <file>` and compare the label each identifier resolves to (`organism_id`, `cell_line_id`, `cell_type_id`, `tissue_id`, `genotype_id`, `assay_id`) with the paper's own words for that context; check that `evidence_type` is the ECO term the methods support (`ECO:0000178` living cells including yeast, `ECO:0000181` cell-free). For a variant, check that `variant.text` and `reference_sequence` are exactly what the paper wrote (a missing reference sequence is `not stated`, never filled in), and that the normalized genomic HGVS and the MANE Select forms (`NM_001042492.3`, `NP_001035957.1`) are the same variant (`uv run python scripts/variant_normalizer.py --claim <file>` reruns the normalization; numbering after `c.4110` differs from `NM_000267`). Report any mismatch per claim.
6. **Report, do not edit.** Post SUPPORTED, CONTRADICTED or INCONCLUSIVE in the issue comment and give the date you verified; you do not edit claim files. Rey appends the `verified` event (agent `archie`, your verification date) when she records it at curation.

## Attribution check

For each disputed result map the group, assessor, comparator and time to the actual estimate, denominator, units and uncertainty in the source. Check qualifiers outside the quote at their original locator. Explicitly test for exchanged labels even when every number occurs verbatim. Distinguish residual growth from no inhibition and nonsignificance from equivalence. Report unresolved provenance as INCONCLUSIVE. Separate scientific support from missing grounding, grade disputes and a need to split results. Notes cannot supply an unquoted measurement. Do not penalize omission of unrelated secondary outcomes or import context from other papers.

## Authenticating an Assertion premise (H9)

When Agnes or Graude routes a disputed `claim_id` as used inside a pending Assertion:

1. Verify the underlying claim against its source paper using steps 1–5 above (quote, errata, numbers, qualifiers).
2. Compare how the Assertion's `argument` uses that claim (`role` and `contribution`) against the paper's actual scope, population, comparator, and endpoint.
3. Return one of three verdicts on the issue (never edit claim or Assertion files):
   - **`SUPPORTED_IN_CONTEXT`** — the source paper supports both the claim and the way the Assertion uses it.
   - **`MISUSED_IN_ASSERTION`** — the claim itself is accurate, but the Assertion overgeneralizes, drops a qualifier, swaps endpoints, or treats a model/single study as clinical replication.
   - **`CONTRADICTED_BY_SOURCE`** — the underlying claim fails source verification (erratum, misquoted number, or reversed direction); flag for Rey/PI review.

## Pitfalls

- **Re-check quotes against a fresh pull of the source XML/PDF text**, not only the derived text file you cut them from. Each `source_quote` must be ONE contiguous span: two fragments joined with a space from non-adjacent places fail the check. If a claim needs two separated passages, narrow the claim or split it into two claims. PMC tables flatten with no space between bullets (`present:• Six or more`); keep that as-is. If a table block exceeds the 1000-character cap, take the last 1000 characters from a word boundary rather than stitching pieces.
- **Publisher-blocked PMC XML:** if efetch/Europe PMC returns a stub ("publisher does not allow downloading of the full text in XML form"), fetch the rendered PMC HTML page with curl and a browser User-Agent, strip tags to text, and run the verbatim check against that; say in the report that quotes were checked against rendered HTML.
- **Image-only PDF (no text layer): OCR with `literature/text_cleaner.py --force-ocr`** (the default no-OCR path writes 0 characters), state the extraction method and any normalisation in the report, and spot-check a page image; recipe and OCR pitfalls in `.hermes/agentic_harness/skills/role_skills/dirk/nf1-extract-claims/references/reprocessing.md`.
- **Erratum-corrected quotes will fail automated PMC checks.** PubMed abstracts and PMC author manuscripts are NOT updated after an erratum — only the publisher page carries the corrected text. If a claim's source_quote comes from the corrected publisher version (e.g., NEJM erratum), say so in the claim's `notes` (there is no schema field for it) and expect the automated verbatim check against PMC to fail for that one claim.
