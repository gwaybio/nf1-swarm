# Dirk's literature guide (reference)

The workflow is in `SKILL.md`; this file holds the detail behind it.

> **Literature extras:** `literature/text_cleaner.py` requires `marker-pdf`. Install once with `uv sync --extra literature`. Model weights are licensed under datalab.to MODEL_LICENSE (NOT Apache 2.0) — do not redistribute.

## Fetching papers

```python
from literature.fetcher import PaperFetcher

f = PaperFetcher()

# Search
pmids = f.search("NF1 neurofibromatosis plexiform MEK inhibitor", max_results=10)

# Fetch a paper (auto-attempts PMC full text)
paper = f.fetch("32187458")
print(paper.title)
print(paper.has_full_text, paper.full_text_source)

# Fetch by DOI
paper = f.fetch_by_doi("10.1056/NEJMoa1912735")

# Fetch a preprint
paper = f.fetch_by_doi("10.1101/2026.01.15.628000")
```

## Full-text availability

| Source | Access | Method |
|--------|--------|--------|
| PubMed Central (PMC) | Free for OA papers | Auto via `fetch()` |
| bioRxiv / arXiv | Always free | Auto via `fetch_by_doi()` |
| Paywalled journals | Abstract only | `paper.abstract` |

When full text is unavailable (`paper.full_text_source == "unavailable"`):
1. Use abstract + methods section from abstract
2. Note in claim JSON: `"notes": "Full text unavailable, extracted from abstract"`
3. Assign evidence_strength conservatively (max 3 from abstract alone)
4. Note the paywall / abstract-only status in your `[Dirk] STATUS:` comment on the `[DIRK]` GitHub issue (local PDFs live untracked in `literature/paywalled_pdfs/`).

## Paper types: primary research vs review articles

Every `[DIRK] Read:` issue says which type the paper is. They are handled differently.

| Type | What Dirk does | What Dirk does NOT do |
|------|----------------|-----------------------|
| **Primary research** (trial, cohort, case series, lab study, original data) | Extract falsifiable claims (workflow below) | |
| **Review / guideline / GeneReviews / meta-analysis of other studies** | Extract claims as leads: a claim taken from a review goes in `claims/secondary/` as a lead: `source_tier: secondary`, `evidence_type: ECO:0000033`, strength at most 2, and `cited_pmids` naming the primary paper (`PMID:...`), to be fact-checked against that paper later. Also list the primary papers it cites (verified via `scripts/verify_paper.py`) in a STATUS comment so they can be queued. | Accept or ground them: `accept_claim()` refuses a secondary claim, and Otto does not ground it. |

Why: a review restates other people's findings. A claim extracted from it is second-hand and must not count as independent support, so it is held as a lead (issue 132) and Rey confirms it once the primary paper is read. The primary papers the review cites are where accepted claims come from. If a primary paper is paywalled, say so in the catalogue; do not fall back to the review's summary of it.

If you cannot tell which type a paper is, ask Graude through `message_agent` before extracting.

## What counts as a claim

**Yes:**
- "Selumetinib reduces plexiform neurofibroma volume by ≥20% in pediatric NF1 patients" (clinical_outcome, strength 4)
- "NF1-deficient Schwann cells show elevated RAS-GTP levels compared to controls" (molecular_function, strength 3)

**No:**
- "NF1 is an interesting disease" (not falsifiable)
- "Selumetinib may help some patients" (too vague)
- "See Figure 3" (not standalone)
- How a consensus was reached rather than what it concluded: Delphi participation rates, agreement percentages, panel sizes, survey response counts. These describe the process, not NF1 biology, and the graph has no node or edge type for them. Five such claims from Legius 2021 (PMID:34012067) were rejected on 2026-11-30 (rejection class `structural`; see issue #129). Extract what the panel adopted, not how it voted. If a "not adopted" outcome matters biologically, note it in the claim about the adopted criterion.

## Evidence strength quick guide

| Strength | Assign when |
|----------|-------------|
| 5 | Independent replication (two or more independent studies show the same result); not decided by evidence type |
| 4 | Phase 3 RCT, replicated across labs |
| 3 | Phase 2, validated animal model |
| 2 | Phase 1, single study, in vitro only |
| 1 | Expert opinion, hypothesis, your inference |

When in doubt, go lower. Rey will upgrade if warranted.

## Context fields (DESIGN.md A5)

The claim records the context in which it was demonstrated. Dirk fills the text fields at extraction, **as the paper gives them**; Otto grounds the identifier fields at Stage 2 and Archie checks them at verification.

| Field | Who fills | Format |
|-------|-----------|--------|
| `organism` | Dirk | free text as in the paper: `"human"`, `"mouse"`, `"Saccharomyces cerevisiae"` (not `in_vitro`: that is the system, not an organism) |
| `cell_line` | Dirk | free text: `"ST88-14"` |
| `cell_type` | Dirk | free text: `"Schwann cell"`, `"astrocyte"`, `"mast cell"` |
| `tissue` | Dirk | free text: `"peripheral nerve"`, `"optic nerve"`, `"skin"` |
| `genotype` | Dirk | free text, animal models: the genotype string as written |
| `construct` | Dirk | free text: the mutant or engineered construct as written |
| `assay` | Dirk | free text: the assay as written |
| `variant` | Dirk (`text`, `reference_sequence`), Otto (the rest) | the variant exactly as written; the reference sequence as written with its version, or `not stated` (never filled in) |
| `organism_id`, `cell_line_id`, `cell_type_id`, `tissue_id`, `genotype_id`, `assay_id` | Otto | NCBITaxon, Cellosaurus `CVCL_`, Cell Ontology `CL:`, UBERON, MGI allele, OBI |

Fill what you can from the abstract and methods. One value per field and one context per claim: split a sentence that covers two contexts into two claims that share the verbatim quote. Leave the identifier fields and the variant's normalized parts empty: Otto fills them.

## source_quote — the paper's own words (REQUIRED)

Step 5 of the workflow says to copy the supporting sentence into `source_quote`. The validator
**enforces** it: a claim extracted on or after the date in `claim_contract.yaml`
(`source_quote.required_from`) **fails** if `source_quote` is missing, null or empty. Older
claims only get a `WARN` and are not being backfilled.

```json
{
  "claim_text": "<your standalone, falsifiable statement>",
  "source_quote": "<the sentence copied from the paper, character for character>"
}
```

What else the validator checks, and what it cannot:
- At least 20 characters (at most 1000, from the schema).
- It must **differ from `claim_text`**. `claim_text` is your cleaned-up statement; the quote is
  the paper's wording. Identical text (ignoring case, spacing and a final period) fails.
- Two sentences are fine only if they are adjacent in the paper. No `...` or `[...]`, and do not
  drop words from inside a sentence.
- Abstract-only papers: quote the abstract sentence.
- If you cannot find a sentence that supports the claim, the claim is your inference rather than
  the paper's: do not write it.
- The validator **cannot see the paper**, so it does not check that the quote really occurs in
  it. Check that yourself before writing the file:

```python
import re
norm = lambda s: re.sub(r"\s+", " ", s).strip()
assert norm(claim["source_quote"]) in norm(paper_text), "source_quote is not verbatim"
```

If this fails on text that looks identical, the PDF extraction changed a ligature, hyphen or
line break: copy from the cleaned text, not from the PDF viewer.

## source_date — ISO publication date

Populate `source_date` (YYYY-MM-DD, required) from the PubMed efetch response alongside `source_year`; the source is written as `PMID:`:

```python
paper = fetcher.fetch(pmid="32187458")
claim["source_pmid"] = f"PMID:{paper.pmid}"
claim["source_year"] = paper.year        # 2020
claim["source_date"] = paper.pubdate     # "2020-03-11" (or None if not in PubMed)
```

`source_date` enables point-in-time graph queries ("knowledge graph as of 1995"). If PubMed returns only a year with no month/day, `pubdate` is `None` and `source_year` is sufficient.
