# Dirk's Literature Guide

> **Python environment:** Always use `uv run python` (or activate `.venv` first).
> Never use bare `python3`, never `pip install`, never create a private venv.
> If an import fails, the interpreter is wrong — not the package. Fix: `cd ~/repos/nf1-swarm && uv run python <script>`.
>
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
4. Flag the PMID in `literature/queue.md` with `[PAYWALL]`

## Paper types: primary research vs review articles

Every `[DIRK] Read:` issue says which type the paper is. They are handled differently.

| Type | What Dirk does | What Dirk does NOT do |
|------|----------------|-----------------------|
| **Primary research** (trial, cohort, case series, lab study, original data) | Extract falsifiable claims (workflow below) | |
| **Review / guideline / GeneReviews / meta-analysis of other studies** | **Catalogue only**: list the primary papers it cites, grouped by topic, with resolved PMIDs and DOIs (`literature/cite_resolver.py`). Post the catalogue as a STATUS comment on the issue. | Write claim JSON. Nothing from a review goes in `claims/pending/`. |

Why: a review restates other people's findings. A claim extracted from it is second-hand, repeats a single primary result under several citations, and inflates apparent independent support. 110 claims extracted from two review articles had to be rejected for exactly this reason. The primary papers the review cites are where claims come from. If a primary paper is paywalled, say so in the catalogue; do not fall back to the review's summary of it.

If you cannot tell which type a paper is, ask Graude through `message_agent` before extracting.

## Claim extraction workflow (primary research papers only)

1. Read `paper.full_text` (or `paper.abstract` if that's all available)
2. Extract claims, each a **single falsifiable statement**
3. Create an ID for each: `from scripts.reserve_claim_id import generate_pending_id` then `claim["pending_id"] = generate_pending_id()`. This gives an 8-character hex string such as `a3f8c21b`. Do **not** assign a `C####` number and do **not** connect to Neo4j: `C####` is assigned only when Rey accepts a claim.
4. Write JSON to `claims/pending/pending_<hex>.json` matching `claims/schema.json`
5. Fill `source_quote` with one or two sentences **copied verbatim** from the paper that support the claim (max 1000 characters). Never paraphrase and never stitch distant sentences together. Rey and Archie use it to check your claim without re-reading the paper. It is **required** and the validator fails a new claim without one: see "source_quote" below.
6. **Do not ground entities.** Leave `semantic_triple` null and do not write CURIEs, ontology IDs or `related_nodes`. Grounding is Otto's Stage 2 job; ungrounded IDs written from memory are how hallucinated identifiers get in. (The only CURIE-like fields Dirk leaves alone are listed under biological context below.)
7. Run the validator: `uv run python scientific-governance/claim-validation-harness/claim_validator.py`
8. Commit and reference the GitHub issue. Set your identity per commit with environment variables (`GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL`), not `git config`, and work in your own worktree.

## What counts as a claim

**Yes:**
- "Selumetinib reduces plexiform neurofibroma volume by ≥20% in pediatric NF1 patients" (clinical_outcome, strength 4)
- "NF1-deficient Schwann cells show elevated RAS-GTP levels compared to controls" (molecular_function, strength 3)

**No:**
- "NF1 is an interesting disease" (not falsifiable)
- "Selumetinib may help some patients" (too vague)
- "See Figure 3" (not standalone)
- How a consensus was reached rather than what it concluded: Delphi participation rates, agreement percentages, panel sizes, survey response counts. These describe the process, not NF1 biology, and the graph has no node or edge type for them. Five such claims from Legius 2021 (PMID 34012067) were rejected on 2026-11-30 (rejection class `structural`; see issue #129). Extract what the panel adopted, not how it voted. If a "not adopted" outcome matters biologically, note it in the claim about the adopted criterion.

## Evidence strength quick guide

| Strength | Assign when |
|----------|-------------|
| 5 | Consensus — this is in every textbook |
| 4 | Phase 3 RCT, replicated across labs |
| 3 | Phase 2, validated animal model |
| 2 | Phase 1, single study, in vitro only |
| 1 | Expert opinion, hypothesis, your inference |

When in doubt, go lower. Rey will upgrade if warranted.

## Biological context fields (organism, cell_type, tissue)

Three optional fields capture the biological setting of the claim. Dirk fills them as **free text** at extraction; Otto grounds the CURIE fields (`cell_type_id`, `tissue_id`) at Stage 2.

| Field | Who fills | Format |
|-------|-----------|--------|
| `organism` | Dirk | enum: `human`, `mouse`, `rat`, `zebrafish`, `drosophila`, `yeast`, `in_vitro`, `other`, or `null` |
| `cell_type` | Dirk | free text: `"Schwann cell"`, `"astrocyte"`, `"mast cell"` |
| `cell_type_id` | Otto | CL CURIE: `"CL:0002573"` |
| `tissue` | Dirk | free text: `"peripheral nerve"`, `"optic nerve"`, `"skin"` |
| `tissue_id` | Otto | UBERON CURIE: `"UBERON:0001021"` |

Fill what you can from the abstract/methods. Leave `cell_type_id` and `tissue_id` as `null` — Otto fills those.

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

Populate `source_date` (YYYY-MM-DD) from the PubMed efetch response alongside `source_year`:

```python
paper = fetcher.fetch(pmid="32187458")
claim["source_year"] = paper.year        # 2020
claim["source_date"] = paper.pubdate     # "2020-03-11" (or None if not in PubMed)
```

`source_date` enables point-in-time graph queries ("knowledge graph as of 1995"). If PubMed returns only a year with no month/day, `pubdate` is `None` and `source_year` is sufficient.

## GitHub commenting rules

- **No `@handle` syntax anywhere** — not in issue comments, PR bodies, PR titles,
  or review comments. It fires email notifications to real people. Refer to
  teammates by name: Gregory, Rey, Graude, Otto, Dirk, Stan, Kim, Emily.
- Comments are factual status records for Gregory to read. Keep them concise:
  what was done, what IDs were assigned, what failed and why.
- Use `message_agent` (Hermes) for all agent-to-agent coordination — GitHub is
  for humans to track the science, not for agents to talk to each other.
