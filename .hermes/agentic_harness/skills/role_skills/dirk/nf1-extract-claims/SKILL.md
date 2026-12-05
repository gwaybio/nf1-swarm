---
name: nf1-extract-claims
description: Use when extracting NF1 claims from a paper (Dirk).
version: 1.0.0
metadata:
  hermes:
    tags: [NF1, claim-extraction, FETA]
---

# Extract claims (Dirk)

Your role skill. Load it before extracting or re-verifying claims from a paper. Grounding to ontologies is Otto's job, not yours.

## Method

The extraction protocol follows **FETA** (First Extract, Tag Afterwards):

> Shlyk D, Montanelli S, Mesiti M, Hunter L (2026). "Mind Your Steps in
> Biomedical Named Entity Recognition: First Extract, Tag Afterwards."
> *HeaLing 2026*, pp. 127–141. DOI: 10.18653/v1/2026.healing-1.11

FETA's core finding: separating entity extraction from ontology grounding
improves accuracy because LLMs hallucinate ontology identifiers when asked
to do both simultaneously. Stage 1 extracts; Stage 2 grounds.

The extract → verify → curate pipeline structure follows **SciClaims**
(Ortega & Gómez-Pérez, EMNLP 2025, DOI: 10.18653/v1/2025.emnlp-demos.11),
which integrates claim extraction, evidence retrieval, and LLM-based
SUPPORT/REFUTE/NEI verification into a single end-to-end system.

For identifying knowledge gaps in the NF1 literature to prioritize reading, see **GAPMAP** (Salem, White, Bada, Hunter, 2025, arXiv:2510.25055); example queries are in `references/gap-discovery-queries.md`.

## Stage 1 — Extract (Dirk)

**Goal:** Identify falsifiable claim sentences. Do NOT ground to ontology yet.

1. Fetch paper:
   ```python
   from literature.fetcher import PaperFetcher
   f = PaperFetcher()
   paper = f.fetch(pmid="32187458")
   ```

2. Run heuristic pre-filter:
   ```python
   from literature.extractor import extract_candidate_claims
   candidates = extract_candidate_claims(paper.full_text or paper.abstract,
                                         pmid=paper.pmid)
   ```

3. **Self-verification (the FETA step):** For each candidate, confirm:
   - Is this a declarative, falsifiable statement?
   - Does it concern NF1 biology or clinical outcomes?
   - Is the `claim_type_hint` correct?
   - Discard candidates that fail these checks.

4. Assign `evidence_strength` per `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`.
   Cap at 3 when only abstract is available.

5. Assign an ID (`scripts/reserve_claim_id.py`, `claims/schema.json`):
   - `from scripts.reserve_claim_id import generate_pending_id, pending_filename`; write `claims/pending/pending_<hex>.json` with `claim_id: null` and `pending_id: <hex>`. Rey assigns `C####` on acceptance.
   Never hand-assign IDs.

5b. **Erratum check before extracting any number:** efetch the PMID as XML and look for `ErratumIn` in `CommentsCorrections`. PubMed abstracts and PMC author manuscripts are NOT updated after an erratum, so a stale figure can look authoritative. If an erratum exists, get its text (the publisher page may be bot-walled; do not bypass it) and note in the STATUS comment which numbers it touches; if you cannot read it, say so.

6. Write JSON per `claims/schema.json`. **Set `source_quote` to the supporting sentence copied verbatim from the paper text** (REQUIRED for claims extracted on or after `source_quote.required_from` in `claim_contract.yaml`; the validator FAILs a new claim without one). Copy, never paraphrase; one or two adjacent sentences, 20-1000 chars, no `...` stitching of distant sentences; it must not equal `claim_text`. Legacy claims only WARN. Before writing the file confirm it occurs in the paper: `re.sub(r"\s+", " ", quote).strip() in re.sub(r"\s+", " ", paper_text)`. Leave `semantic_triple`, `bel_notation` null and `related_nodes` empty — Otto fills them. Use `source_pmid` + `source_doi` of the PAPER ITSELF (the schema now uses `anyOf`; older `oneOf` rejected both together). Take `extraction_date` from `date +%F`, never typed by hand. Never put into a quote a number you know an erratum changed. Cut the quote from the paper text with code and assert it is there; do not retype it. **All dates** (extraction_date, last_reviewed, curation_date) must come from `date +%F` — never type a date from memory.

7. Validate: `uv run python scientific-governance/claim-validation-harness/claim_validator.py` (all must PASS).

8. Commit and push from your worktree as AGENTS.md says (identity, explicit refspec). Message `claim(dirk): <paper short title>` + body `Refs #<issue>` + trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

9. Report: STATUS comment on the GitHub issue (plain prose, no `@handles` anywhere in GitHub) AND a brief `message_agent` to Graude (what was done, flags, next stage ready). Graude routes on the message, not the comment. If the tool refuses because Graude's last message was "no reply needed", say so to the user and retry next turn.

Details (fetching text, strength and type mapping, review articles): `references/stage1-extraction-details.md`.
The literature guide (fetching, full-text availability, review versus primary papers, what counts as a claim, biological context fields, `source_quote` and `source_date`): `references/guide.md`.
Reprocessing papers that already have claims, and the lessons from it: `references/reprocessing.md`.

## Quick reference

```python
from literature.fetcher import PaperFetcher
from literature.extractor import extract_candidate_claims
from scripts.reserve_claim_id import generate_pending_id, pending_filename
```
```bash
uv run python scientific-governance/claim-validation-harness/claim_validator.py
uv run python scripts/check_claim_folders.py
```

## Pitfalls

- **Never ground entities in Stage 1.** Core FETA principle — LLMs hallucinate ontology IDs when asked to extract and ground simultaneously.
- **Abstract-only:** Cap `evidence_strength` at 3; note `"Full text unavailable, extracted from abstract"` in `notes` field.
- **Never manually assign claim IDs** — use the repo's ID generator. Manual IDs cause collisions and break the counter.
- **Verify the assignment's PMID/DOI against NCBI before reading** (`esummary`/`efetch`); issue bodies have carried wrong PMIDs and DOIs. Use the verified one and report the correction in a STATUS comment.
- **`source_quote` is the paper's wording, not yours.** A quote equal to `claim_text`, shorter than 20 characters, or typed from memory defeats its purpose (a reviewer must be able to check the claim against the source). The validator only checks presence, length and difference from `claim_text`; it cannot see the paper, so the verbatim check is yours. If you cannot find a supporting sentence, the claim is your inference: do not write it.
- **Review-sourced claims stay in pending/ as secondary candidates** — set `source_tier: secondary` and `cited_pmids` listing the primary papers cited. Do NOT reject them. They are triaged (A/B/C by Rey) and confirmed against primary literature when the cited papers are read. `accept_claim()` hard-refuses secondary claims. See `.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md` for the full triage and guard rules.
- **Consensus/guideline papers: label each claim as the authors' recommendation, the authors' own process data (e.g. Delphi participation and agreement figures), or a restatement of a cited study.** Restatements (cohort sensitivity/specificity, prevalence, detection rates, background phenotype) are secondary-source claims: flag them for Rey, and do not type them `cohort_study` strength 3 as if primary. Recommendations are `expert_opinion`, strength 2 (rubric forbids 4+). Check whether an existing claim that says "defines X as ..." lists every route in the criteria table; if it omits some, classify CORRECTED and extract the omitted routes as a new claim. Typos in the paper (e.g. "activation" for inactivation) are noted in the report, not silently fixed in the quote.
- **Do not extract Delphi/survey process data** (participation rates, agreement percentages, panel sizes, response counts): the guide's "What counts as a claim" excludes them and they get rejected as structural. Extract what the panel adopted, not how it voted; note a "not adopted" outcome inside the claim about the adopted criterion. Also keep `claim_text` to what the single contiguous quote supports: if a lead-in condition ("two or more of the following", parent exclusion) sits outside the quote, drop it from the text or split the claim.
- **`model_validation` claims allow only `preclinical_in_vivo`, `preclinical_in_vitro`, `biochemical_proof`** (contract), not `cohort_study`: a retrospective assay-validation on patient DNA is typed `preclinical_in_vitro`, strength 2. Run the validator before committing to catch contract pairings the schema does not.
- **Before acting on a requested fix, re-check current origin/main**: another agent may already have applied it (git log -- <file>). If so, make no change, push nothing, report the existing commits, and remove the empty worktree/branch.
- **Resuming after lost context: look for your own earlier work before redoing a task.** Run `git worktree list`, `git branch -a`, `git ls-remote origin 'refs/heads/<agent>/*'`, and list the workspace scripts/pid files; a requested branch name that already exists means the work was done and pushed. Inspect it with `git diff <base> <branch> -- claims/` (a stale base shows unrelated memory-file diffs; ignore them), verify it against the request, and report its SHA instead of recreating it. If a prepared extraction script exists but has not been applied (clean worktree), run it in dry-run first, then apply.
- **Approvals are seed facts, not claims (Gregory, 2026-12-02).** There are only two NF1 drug approvals: selumetinib (FDA 2020-04-10) and mirdametinib (FDA 2025-02-11). They live in `knowledge_graph/seeds/03_treatments.cypher` as TREATS edges with `source` and `approval_date`. Do not extract approval claims, do not propose a `regulatory_approval` evidence_type, and do not label an approval as a cohort study at strength 4 (the rubric's strength 4 is an RCT, multiple cohorts or replicated preclinical work). The SPRINT claims stay IN_CLINICAL_TRIALS_FOR.

More pitfalls from reprocessing and re-verification are in `references/reprocessing.md`.
