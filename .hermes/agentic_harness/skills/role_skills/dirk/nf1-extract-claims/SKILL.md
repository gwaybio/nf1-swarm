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

## Paper scope and citation boundary

Before extracting claims, classify the paper into one of three scopes:

- **`core_germline_nf1`**: Primary focus is germline NF1 in humans (any biological, genetic, clinical, or tumor aspect of people with NF1), germline NF1-overlap RASopathies or differential diagnosis (e.g., Legius syndrome / *SPRED1*), neurofibromin biology/signaling, or *NF1* model systems.
- **`somatic_or_peripheral`**: Primary focus is sporadic cancer in non-NF1 patients where *NF1* appears only as a somatic mutation, or an adjacent topic/method where NF1 is peripheral.
- **`off_topic`**: No genuine NF1 or NF1-relevant RASopathy biological or clinical content.

**Extraction rule:**
- `core_germline_nf1`: extract all falsifiable NF1 claims as usual.
- `somatic_or_peripheral`: still extract any genuine, falsifiable NF1-specific claims (explicitly stating the sporadic/somatic context in `claim_text` so it is never conflated with germline NF1), and ignore unrelated genes/findings in the rest of the paper.
- `off_topic` (or peripheral papers with 0 NF1 claims): extract 0 claims and note skipped in `literature/processed.md` so it is not re-read.

**Citation boundary:**
- Only nominate `cited_primary_pmids` for `core_germline_nf1` papers, selecting cited primary studies whose in-text citation context indicates germline NF1, germline NF1-overlap RASopathies/differential diagnosis, neurofibromin biology/signaling, or *NF1* model systems (skipping incidental sporadic pan-cancer cohorts and generic methods references).
- Always state `Scope: <core_germline_nf1|somatic_or_peripheral|off_topic>` in the `[Dirk] STATUS:` comment on the GitHub issue.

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

6. Write JSON per `claims/schema.json`. **Set `source_quote` to the supporting sentence copied verbatim from the paper text** (REQUIRED for claims extracted on or after `source_quote.required_from` in `claim_contract.yaml`; the validator FAILs a new claim without one). Copy, never paraphrase; one or two adjacent sentences, 20-1000 chars, no `...` stitching of distant sentences; it must not equal `claim_text`. Legacy claims only WARN. Before writing the file confirm it occurs in the paper: `re.sub(r"\s+", " ", quote).strip() in re.sub(r"\s+", " ", paper_text)`. Leave `semantic_triple`, `bel_notation` null and `related_nodes` empty — Otto fills them. Use `source_pmid` + `source_doi` of the PAPER ITSELF, written as `PMID:12345678` and `DOI:10.xxxx/yyyy` (the same forms in `cited_pmids` and `supporting_dois`), and set `source_date` (required, from PubMed). Write `curation_history` with one `extracted` event, `{"event": "extracted", "date": <date +%F>, "agent": "dirk"}`, and `agent_type: text_mining_agent`; the date is never typed by hand. Never put into a quote a number you know an erratum changed. Cut the quote from the paper text with code and assert it is there; do not retype it. **All dates** (the `extracted` event, `last_reviewed`) must come from `date +%F` — never type a date from memory.

6b. **Context, knowledge level and evidence type** (DESIGN.md A5 and A6; fields in `claims/schema.json`):
   - Context: record `organism`, `cell_line`, `cell_type`, `tissue`, `genotype`, `construct`, `assay` and the `variant` (`text` and `reference_sequence`) as text exactly as the paper gives it, and leave the identifier fields (`*_id`) and the variant's normalized parts empty for Otto. One context per claim: a sentence that covers two contexts (\"yeast RAS2 and human H-ras\") is split into two claims that share the verbatim quote. `reference_sequence` is as the paper wrote it, with its version, or `not stated`; never fill it in. `in_vitro` is not an organism.
   - `knowledge_level`: set it per claim from the wording of the claim, using only `observation` (what was measured in a specific study), `statistical_association` (an association or correlation in a cohort), `knowledge_assertion` (a conclusion, consensus or fact), `prediction` (a computational or inferred result) or `not_provided` (cannot be determined). There is no default by evidence type; meanings are in DESIGN.md A6.
   - `evidence_type`: one of the eight ECO ids (`references/stage1-extraction-details.md`). From the methods section: `ECO:0000178` for living cells, including cultured cells and yeast; `ECO:0000181` for cell-free assays on purified components.

6c. **Literature entries:** when the paper you are reading reinforces or contradicts an older claim (find it through the triple index; claims without a triple are not in it, so say so if you cannot find one), append one entry to that claim's `literature_history`: `{\"event\": \"reinforced_by\" or \"contradicted_by\", \"pmid\": \"PMID:...\", \"date\": <the paper's publication date>}` and nothing else, by a textual edit so the diff is only the added lines. Name it in the STATUS comment; Rey confirms it when she curates the new claim.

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
- **Review-sourced claims stay in pending/ as secondary candidates** — set `source_tier: secondary`, `evidence_type: ECO:0000033`, strength at most 2, and `cited_pmids` listing the primary papers cited (as `PMID:...`). Do NOT reject them. They are triaged (A/B/C by Rey) and confirmed against primary literature when the cited papers are read. `accept_claim()` hard-refuses secondary claims. See `.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md` for the full triage and guard rules.
- **Consensus/guideline papers: label each claim as the authors' recommendation, the authors' own process data (e.g. Delphi participation and agreement figures), or a restatement of a cited study.** Restatements (cohort sensitivity/specificity, prevalence, detection rates, background phenotype) are secondary-source claims: flag them for Rey, and do not type them `ECO:0000180` strength 3 as if primary. Recommendations are `ECO:0000034`, strength 2 (the rubric allows it only at 1 and 2). Check whether an existing claim that says "defines X as ..." lists every route in the criteria table; if it omits some, classify CORRECTED and extract the omitted routes as a new claim. Typos in the paper (e.g. "activation" for inactivation) are noted in the report, not silently fixed in the quote.
- **Do not extract Delphi/survey process data** (participation rates, agreement percentages, panel sizes, response counts): the guide's "What counts as a claim" excludes them and they get rejected as structural. Extract what the panel adopted, not how it voted; note a "not adopted" outcome inside the claim about the adopted criterion. Also keep `claim_text` to what the single contiguous quote supports: if a lead-in condition ("two or more of the following", parent exclusion) sits outside the quote, drop it from the text or split the claim.
- **`model_validation` claims allow only `ECO:0000179`, `ECO:0000178`, `ECO:0000181`** (and `ECO:0000033` for a secondary claim), not `ECO:0000180`: a retrospective assay-validation on patient DNA is typed by its methods (`ECO:0000181` for a cell-free assay), strength 2. Run the validator before committing to catch contract pairings the schema does not.
- **Before acting on a requested fix, re-check current origin/main**: another agent may already have applied it (git log -- <file>). If so, make no change, push nothing, report the existing commits, and remove the empty worktree/branch.
- **Resuming after lost context: look for your own earlier work before redoing a task.** Run `git worktree list`, `git branch -a`, `git ls-remote origin 'refs/heads/<agent>/*'`, and list the workspace scripts/pid files; a requested branch name that already exists means the work was done and pushed. Inspect it with `git diff <base> <branch> -- claims/` (a stale base shows unrelated memory-file diffs; ignore them), verify it against the request, and report its SHA instead of recreating it. If a prepared extraction script exists but has not been applied (clean worktree), run it in dry-run first, then apply.
- **Approvals are seed facts, not claims (Gregory, 2026-12-02).** There are only two NF1 drug approvals: selumetinib (FDA 2020-04-10) and mirdametinib (FDA 2025-02-11). They live in `knowledge_graph/seeds/03_treatments.cypher` as TREATS edges with `source` and `approval_date`. Do not extract approval claims, do not propose a `regulatory_approval` evidence_type, and do not label an approval as a clinical study at strength 4 (the rubric's strength 4 is a single well-powered clinical study, multiple independent cohorts or replicated preclinical work).

More pitfalls from reprocessing and re-verification are in `references/reprocessing.md`.
