---
name: nf1-extract-claims
description: Use when extracting NF1 claims from a paper (Dirk).
version: 1.1.0
metadata:
  hermes:
    tags: [NF1, claim-extraction, FETA]
---

# Extract claims (Dirk)

Your role skill. Load before extracting or re-verifying claims from a paper. Grounding to ontologies is Otto's job — never ground entities in Stage 1 (FETA separation).

## Stage 1 — Extract

1. **Verify PMID/DOI & check errata:** Confirm the assignment's PMID/DOI against NCBI (`esummary`/`efetch`) — issue bodies have carried wrong IDs; report any correction in your STATUS comment. Before extracting numbers, check PubMed XML `CommentsCorrections` for `ErratumIn` (PubMed abstracts and PMC author manuscripts are not updated after errata). If an erratum exists, inspect it without bypassing bot walls and note which numbers it affects.
2. **Fetch & pre-filter:**
   ```python
   from literature.fetcher import PaperFetcher
   from literature.extractor import extract_candidate_claims
   paper = PaperFetcher().fetch(pmid="32187458")
   candidates = extract_candidate_claims(paper.full_text or paper.abstract, pmid=paper.pmid)
   ```
3. **Self-verify (FETA):** Keep only declarative, falsifiable statements about NF1 biology or clinical outcomes with the right `claim_type_hint`. Discard vague or out-of-scope candidates.
4. **Assign strength & ID:**
   - Assign `evidence_strength` per `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`. Cap at **3** when only the abstract is available (note `"Full text unavailable, extracted from abstract"` in `notes`).
   - Generate IDs via `from scripts.reserve_claim_id import generate_pending_id, pending_filename, secondary_filename`. Never hand-assign IDs. Write primary claims to `claims/pending/pending_<hex>.json` and secondary claims (`source_tier: secondary`) to `claims/secondary/pending_<hex>.json`, with `claim_id: null` and `pending_id: <hex>`.
5. **Write JSON per `claims/schema.json`:**
   - **`source_quote` (required):** Copy verbatim from the paper text (1–2 adjacent sentences, 20–1000 chars, no `...` stitching, must differ from `claim_text`). Cut with code and assert `re.sub(r"\s+", " ", quote).strip() in re.sub(r"\s+", " ", paper_text)` — never retype or include a number superseded by an erratum.
   - Leave `semantic_triple` and `bel_notation` null, and `related_nodes` empty (Otto fills them).
   - Set `source_pmid` (`PMID:12345678`), `source_doi` (`DOI:10.xxxx/yyyy`), `source_date` (from PubMed), `agent_type: text_mining_agent`, and `curation_history: [{"event": "extracted", "date": "<date +%F>", "agent": "dirk"}]`. Take all dates from `date +%F`, never memory.
   - **Context (DESIGN.md A5):** Record `organism`, `cell_line`, `cell_type`, `tissue`, `genotype`, `construct`, `assay`, and `variant` (`text`, `reference_sequence` as written or `"not stated"`) verbatim as text; leave all `*_id` and normalized variant fields empty for Otto. Split sentences covering multiple contexts into separate claims sharing the quote. `in_vitro` is not an organism.
   - **`knowledge_level` (DESIGN.md A6):** Set per claim from wording (`observation`, `statistical_association`, `knowledge_assertion`, `prediction`, or `not_provided`); no default by evidence type.
   - **`evidence_type`:** One of the eight ECO IDs in `claim_contract.yaml` (`ECO:0000178` living cells/yeast, `ECO:0000181` cell-free assays; `model_validation` allows only `ECO:0000179`, `ECO:0000178`, `ECO:0000181`, or `ECO:0000033` for secondary).
   - **Source boundary:** Use only this paper and its verified corrections. Before looking up related claims, freeze the extraction (including the original quote). Never import a qualifier from the queue, a related paper or a previous claim. Keep each result tied to its reported model or group, comparator, assay or analytical method (any ECO), exposure, time, assessor, denominator and uncertainty where applicable. Split contrasts when interpretation differs; preserve shared populations. Do not turn continued growth into zero inhibition or nonsignificance into equivalence. The quote must support the asserted result, including its numbers and attribution. Split independently testable measurements from different passages into separately quoted claims. In `notes`, anchor necessary method or table context with an exact phrase and location, never substitute notes for result evidence. Flag inaccessible tables; never guess.
   - **After extraction only:** Preserve explicit study IDs, reuse and corrections with source locations. Check a cited prior claim only for an explicit replication or challenge; append `literature_history` per A4 (PMID and publication date) for Rey to confirm. Do not infer agreement from matching triples. Flag uncertain relationships separately; never rewrite the frozen extraction from a lookup.
6. **Validate, commit, push, report:**
   - Run `uv run python scientific-governance/claim-validation-harness/claim_validator.py`, `check_cited_pmids.py`, and `scripts/check_claim_folders.py` (0 failures).
   - Commit in your worktree (`claim(dirk): <paper short title>`, body `Refs #<issue>`, trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), push with explicit refspec, post a `[Dirk] STATUS:` comment on the issue (zero `@` handles), and notify Graude.

## Pitfalls

- **Review/secondary claims (`claims/secondary/`):** Restatements of cited studies get `source_tier: secondary`, `evidence_type: ECO:0000033`, strength ≤ 2, and verified `cited_pmids` (`PMID:...`). Save to `claims/secondary/pending_<hex>.json` — not `claims/pending/`. Do not reject them.
- **Consensus/guideline papers:** Distinguish authors' adopted recommendations (`ECO:0000034`, strength ≤ 2) from restatements of cited studies (secondary) and Delphi/survey process stats (skip — participation/agreement % are not biology claims). Keep `claim_text` strictly within what the single contiguous `source_quote` supports; note paper typos in your report, not silently in the quote.
- **Drug approvals are seed facts, not claims:** Only selumetinib and mirdametinib are FDA-approved for NF1 (`knowledge-graph/seeds/03_treatments.cypher`). Do not extract regulatory approval claims or invent a `regulatory_approval` evidence type.
- **Check prior state before redoing work:** Check `git log` on `origin/main`, `git worktree list`, and `git ls-remote origin 'refs/heads/dirk/*'` so you do not duplicate already-pushed work.

## On-demand references
Load only when needed: `references/stage1-extraction-details.md` (fetching, ECO mapping, reviews), `references/guide.md` (full extraction guide), `references/reprocessing.md` (reprocessing existing papers), `references/gap-discovery-queries.md` (GAPMAP queries).
