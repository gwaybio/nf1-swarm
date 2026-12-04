---
name: nf1-claim-extraction
description: FETA two-stage NF1 claim extraction and grounding.
version: 0.1.0
author: Gregory Way (gwaybio), Hermes Agent
license: BSD-3-Clause
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [NF1, claim-extraction, FETA, ontology, RTX-KG2, biomedical-NLP]
    related_skills: [arxiv, grounded-citations]
---

# NF1 Claim Extraction

Two-stage biomedical claim extraction protocol for the nf1-swarm project.
Full citations for all referenced work are in `CITATION.cff`.

## Methodological basis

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

For entity grounding (Stage 2), we use **RTX-KG2** (Chamberlain et al., 2023)
as the primary oracle — 73+ biomedical knowledge sources in a single
Biolink-compliant TRAPI graph at `https://kg2cploverdb.transltr.io/query`.
This supersedes direct SemMedDB queries; SemMedDB (Kilicoglu & Shin, 2012)
was deprecated by NLM in December 2024 and is now incorporated into RTX-KG2.

For identifying knowledge gaps in the NF1 literature to prioritize reading,
see **GAPMAP** (Salem, White, Bada, Hunter, 2025, arXiv:2510.25055).

## When to Use

- Dirk: extracting structured claims from NF1 papers
- Otto: grounding extracted entities to canonical CURIEs via RTX-KG2
- Don't use for: general web research, non-NF1 biology

## Prerequisites

- Repo at `~/repos/nf1-swarm`
- Neo4j running: `sudo systemctl start neo4j`
- **APOC plugin required** — `reserve_claim_id()` uses `apoc.lock.nodes()` for atomic counter increment. APOC is a Neo4j server-side plugin, not a Python package. In CI it is enabled via `NEO4J_PLUGINS='["apoc"]'` on the Docker run command. Locally: install via `neo4j-admin plugin install apoc` or set in `neo4j.conf`.
- Python env: `cd ~/repos/nf1-swarm` (use `uv run python ...`)
- RTX-KG2 API: `https://kg2cploverdb.transltr.io/query`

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

5. Assign an ID. Check `scripts/reserve_claim_id.py` and `claims/schema.json` first: the repo moved to a two-stage ID system.
   - Current: `from scripts.reserve_claim_id import generate_pending_id, pending_filename`; write `claims/pending/pending_<hex>.json` with `claim_id: null` and `pending_id: <hex>`. Rey assigns `C####` on acceptance.
   - Legacy (only if the repo still says so): `next_claim_id(session)` against Neo4j (needs APOC).
   Never hand-assign IDs either way.

5b. **Erratum check before extracting any number:** efetch the PMID as XML and look for `ErratumIn` in `CommentsCorrections`. PubMed abstracts and PMC author manuscripts are NOT updated after an erratum, so a stale figure can look authoritative. If an erratum exists, get its text (the publisher page may be bot-walled; do not bypass it) and note in the STATUS comment which numbers it touches; if you cannot read it, say so.

6. Write JSON per `claims/schema.json`. **Set `source_quote` to the supporting sentence copied verbatim from the paper text** (REQUIRED for claims extracted on or after `source_quote.required_from` in `claim_contract.yaml`; the validator FAILs a new claim without one). Copy, never paraphrase; one or two adjacent sentences, 20-1000 chars, no `...` stitching of distant sentences; it must not equal `claim_text`. Legacy claims only WARN. Before writing the file confirm it occurs in the paper: `re.sub(r"\s+", " ", quote).strip() in re.sub(r"\s+", " ", paper_text)`. Leave `semantic_triple`, `bel_notation` null and `related_nodes` empty — Otto fills them. Use `source_pmid` + `source_doi` of the PAPER ITSELF (the schema now uses `anyOf`; older `oneOf` rejected both together). Take `extraction_date` from `date +%F`, never typed by hand. Never put into a quote a number you know an erratum changed. Cut the quote from the paper text with code and assert it is there; do not retype it. **All dates** (extraction_date, last_reviewed, curation_date) must come from `date +%F` — never type a date from memory.

7. Validate: `uv run python scientific-governance/claim-validation-harness/claim_validator.py` (all must PASS).

8. Commit and push — see "Git on the shared checkout" below. Message `claim(dirk): <paper short title>` + body `Refs #<issue>` + trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

9. Report: STATUS comment on the GitHub issue (plain prose, no `@handles` anywhere in GitHub) AND a brief `message_agent` to Graude (what was done, flags, next stage ready). Graude routes on the message, not the comment. If the tool refuses because Graude's last message was "no reply needed", say so to the user and retry next turn.

Details (fetching, strength/type mapping, review articles): `references/stage1-extraction-details.md`.
Curation (Rey, Archie): compare each claim with its `source_quote` per `references/source-quote-check.md`.

## Git workflow — worktrees

The shared checkout `~/repos/nf1-swarm` stays on main, read-only. Each agent uses its own worktree, made with the repo script (new branch from `origin/main` with `--no-track`, per-worktree identity, `push.default=current`):
```bash
scripts/new_worktree.sh <agent> <branch>          # e.g. otto otto/regrounding-138
git rev-parse --abbrev-ref @{upstream}            # must FAIL (no upstream)
```
The shared checkout may be on an old main that lacks the script: copy it from `git show origin/main:scripts/new_worktree.sh` (and `enforce_coauthor.sh` beside it) into a temp dir and run it from there.
**Do not use bare `git worktree add -b <branch> <path> origin/main`**: it sets the upstream to `origin/main`, and with `push.default=upstream` a plain `git push origin <branch>` then lands directly on main with no review.
- **Scientific governance changes (specs, the validator and its tests, snapshots, `claims/schema.json`) go through a PR** (`git push origin <branch>:<branch>`, then `gh pr create`), never straight to main; Gregory dispatches review. Edits to accepted claims are ordinary changes and may be pushed to main. After every push READ the output: the destination ref must be your branch. If it says main, stop and report; do not revert or force-push yourself.

- Easiest: `scripts/new_worktree.sh --identity-only <agent> .` inside your worktree sets a per-worktree identity (shared `.git/config` is overwritten by other agents; check `git log -1 --format=%an` after every commit). Otherwise set identity per commit via env vars, not `git config`:
  ```bash
  GIT_AUTHOR_NAME="Rey (nf1-swarm)" GIT_AUTHOR_EMAIL="rey@nf1-swarm.bot" \
  GIT_COMMITTER_NAME="Rey (nf1-swarm)" GIT_COMMITTER_EMAIL="rey@nf1-swarm.bot" \
  git commit -m "..."
  ```
- Pre-commit hook gotcha: use `SKIP=install-commit-msg-hook` and add `Co-authored-by: Gregory Way <gregory.way@gmail.com>` trailer manually.
- Push to main: `git push origin <branch>:main` (fast-forward only, no force). The pre-push hook refuses a push to main that touches the agent harness or scientific governance; those go by PR.
- Clean up: `git worktree remove ~/repos/nf1-swarm-<agent>` when done.
- Never `git checkout` inside `~/repos/nf1-swarm`.
- Stage only your claim files by name; `git stash -u` unrelated changes before switching branches and `git stash pop` after.
- If a commit landed on the wrong branch: `git cherry-pick <sha>` onto main, re-validate, push. Do not rewrite someone else's branch unless it is your own mistaken push, and then use `--force-with-lease` pinned to the exact sha.
- Commit-msg hook requires the Co-authored-by trailer (`uv run pre-commit install --hook-type pre-commit --hook-type commit-msg` once).
- Always `uv run python`; never bare python3/pip for repo code.

## Stage 2 — Tag (Otto)

**Goal:** Ground entities to canonical CURIEs. Check RTX-KG2 for existing evidence.

### Grounding procedure

1. **Resolve names to CURIEs via SRI Name Resolver + Node Normalizer** (preferred over `ground_entity()` — see pitfall below):
   ```python
   import requests
   # Name -> candidate CURIEs
   resp = requests.post('https://name-resolution-sri.renci.org/lookup',
       params={'string': 'selumetinib', 'offset': 0, 'limit': 5,
               'biolink_type': 'biolink:SmallMolecule'}, timeout=30)
   candidates = resp.json()  # list of {curie, label, taxa, ...}

   # Verify canonical CURIE
   resp = requests.post(
       'https://nodenormalization-sri.renci.org/get_normalized_nodes',
       json={'curies': ['CHEBI:90227']}, timeout=30)
   data = resp.json()  # {curie: {id: {identifier, label}, equivalent_identifiers: [...]}}
   ```
   Always filter Name Resolver results by taxon — it returns non-human orthologs first (e.g. horse NF1 as top hit for "NF1"). Check `taxa` field for `NCBITaxon:9606` (human).

2. **Self-verification:** confirm the CURIE resolves to the intended concept. Use `claim_text` context to disambiguate. Document grounding source and date in claim `notes`.

3. **Check RTX-KG2 for existing edges:**
   ```python
   from literature.rtx_kg2 import check_edge_exists
   existing = check_edge_exists('CHEBI:90227', 'MONDO:0003304',
       predicates=['biolink:treats'])
   # If existing: note n_sources and PMIDs in claim notes for Stan
   ```

4. **Fill `semantic_triple`:** predicate must exist in `scientific-governance/scientific-claim-rules/edge_constraints.yaml` on main (read it fresh each task; the vocabulary changes). Pick the predicate by evidence level and domain/range, because the validator checks only that the name exists:
   - Drug -> Disease: `TREATS` only at evidence_strength >= 4 (validator-enforced threshold); `IN_CLINICAL_TRIALS_FOR` below that (single-arm phase 2 = strength 3); `BENEFICIAL_IN_MODELS_OF` for preclinical models. When a drug is FDA-approved, the TREATS edge is backed by a seed fact (Gregory's decision: rare approvals go in seeds, not claims). Trial claims stay on IN_CLINICAL_TRIALS_FOR at strength 3. Both edges coexist on the same Drug-Disease pair.
   - Drug -> Phenotype/Disease (safety): `HAS_ADVERSE_EVENT` for individual adverse-event claims with reported incidence. Summary toxicity profiles ("most common AEs were...") and tolerability findings (dose reductions, discontinuations) are claim-only — no direct edge.
   - Gene/Mutation -> Disease/Phenotype: `GENE_ASSOCIATED_WITH_CONDITION`; Disease -> Phenotype: `HAS_PHENOTYPE`. If the claim text runs Disease -> Gene, flip subject and object. `ASSOCIATED_WITH` is retired; never use it.
   - Check the claimed relation is the one the evidence supports: a gene-disease triple is wrong for a claim about a drug class, and a TARGETS triple needs a Drug subject. A generic class ("a MEK inhibitor") has no single CURIE: leave the triple null and say why rather than substituting the target gene.
   - **Domain/range matters:** subject and object node types must match the predicate's `from`/`to` in edge_constraints.yaml. Gene CAUSES Disease = wrong (needs Mutation); change to GENE_ASSOCIATED_WITH_CONDITION. Gene ACTIVATES Protein = wrong (needs Protein subject too); change the CURIE to UniProt protein. See `references/curation-checklist.md` for decision patterns.
   - If the claim reports a measured clinical outcome (PFS, pain, QoL, motor function), a summary safety/dose event, a null statistical finding, or a natural-history observation, it is **claim-only**: set `semantic_triple` to null and `graph_representation` to `"claim_only"`. These claims get Layer 2 edges (HAS_SUBJECT/HAS_OBJECT) but no Layer 1 coalesced direct edge. Do NOT force them onto TREATS or any other drug-disease predicate.
   - Multi-object claims (e.g. "does not stimulate H-rasVal-12 AND RAS2Val-19") must be split — one triple holds one object. Flag for Dirk to split at extraction. EXCEPTION: when one sentence describes one finding about two objects ("stimulates GTPase activity of RAS2 and H-ras"), keep one claim with the more disease-relevant object (human over yeast) in the triple; second object stays in `related_nodes`. Split only when the objects are truly independent findings.
   - Pre-populated triples from Stage 1 are unverified: re-check every CURIE with the Node Normalizer and every predicate against domain/range before accepting them.
   ```json
   {
     "subject": "selumetinib",
     "subject_id": "CHEBI:90227",
     "predicate": "TREATS",
     "object": "plexiform neurofibroma",
     "object_id": "MONDO:0003304"
   }
   ```
   For **negative / null-result claims** ("does NOT stimulate X", "no change in Y"): never use a contradicting predicate (INHIBITS for "does not activate"). Use the SAME predicate with `result_polarity: negative` in the semantic_triple — but ONLY when the object is at the correct granularity. If the negative result is about a mutant protein and only gene-level CURIEs exist, leave `semantic_triple` null (claim-only) to avoid false contradictions with positive wild-type claims on the same gene pair. SPRINT-type null findings ("no correlation", "no change in visual acuity") are NOT result_polarity=negative — they are claim-only because they don't test a directional hypothesis about the primary relationship. See `references/curation-checklist.md` for the full taxonomy.

5. **Fill `related_nodes`** — exactly one entry for the triple's subject (`"edge_type": "HAS_SUBJECT"`) and one for its object (`"HAS_OBJECT"`), with the node label (Drug, Disease, Gene, ...). `ABOUT` is retired. Never put biological predicates in related_nodes; a third entity goes in `notes` or the report, not in an invented edge type. See `literature/OTTO_GUIDE.md`.

6. **Optional `bel_notation`** for molecular/pathway claims:
   `a(CHEBI:selumetinib) -| path(MONDO:"plexiform neurofibroma")`

7. **Fix rubric conflicts during grounding** when you spot them: `biochemical_proof` requires strength 4-5 per rubric; abstract-only claims are capped at 3. Change `evidence_type` to `preclinical_in_vitro` rather than inflating strength.

8. **When re-grounding rejected claims:** clear `rejection_reason`, `rejection_class`, `curated_by`, `curation_date`, and reset `status` to `"pending"`.

9. **Validate, commit, push, report:** run `uv run python scientific-governance/claim-validation-harness/claim_validator.py` and `uv run python scripts/check_claim_folders.py` (all must PASS), commit in your own worktree per "Git workflow — worktrees", push with an explicit refspec, then post a factual STATUS comment on the GitHub issue listing per claim the grounded triple or the reason it was not grounded, plus the commit SHA, validator result and whether it is ready for Rey. Then send a brief `message_agent` to Graude. Only touch the claim IDs you were assigned; leave held/review-sourced claims byte-identical.
   - When a task says not to edit `notes`, record the ontology/service version (Node Normalizer Babel release, bmt Biolink version, access date) in the STATUS comment instead.
   - Edit claim JSON so that only the intended fields move, and check `git diff` shows nothing else changed. For pending claims a read-modify-write with `json.dumps(indent=2)` is fine. For ACCEPTED claims (hand-formatted arrays such as `supporting_dois`) `json.dumps` reflows unrelated lines: edit by exact-string replace or regex on the raw text, assert each pattern matches exactly once, and `json.loads` the result before writing.
   - When you change the triple, make `related_nodes` agree: every triple endpoint CURIE must appear in `related_nodes` with exactly one label, and that label must be in the predicate's `from`/`to` list (this is how the domain/range validator reads node types). A `Mutation` label on a gene CURIE is wrong: drop it when a `Gene` entry for the same CURIE exists, otherwise relabel it Gene. See `references/curation-checklist.md` (domain/range).

## Quick Reference

```python
# Stage 1: fetch and extract
from literature.fetcher import PaperFetcher
from literature.extractor import extract_candidate_claims
from scripts.reserve_claim_id import generate_pending_id, pending_filename

# Stage 2: ground (use SRI APIs directly; ground_entity() is buggy)
import requests
NAME_RESOLVER = 'https://name-resolution-sri.renci.org/lookup'
NODE_NORMALIZER = 'https://nodenormalization-sri.renci.org/get_normalized_nodes'
from literature.rtx_kg2 import check_edge_exists  # edge lookup works fine
```
```bash
uv run python scientific-governance/claim-validation-harness/claim_validator.py
```

## Pitfalls

1. **Never ground entities in Stage 1.** Core FETA principle — LLMs hallucinate ontology IDs when asked to extract and ground simultaneously.
2. **SemMedDB is deprecated** (Dec 2024). Use RTX-KG2 — SemMedDB content is now incorporated into RTX-KG2.
3. **Ambiguous CURIEs:** NF1 gene = `NCBIGene:4763`; NF1 disease = `MONDO:0018975` (not MONDO:0009981, which is an obsolete/narrower OMIM-mapped term). Always use `claim_text` context to disambiguate before accepting a CURIE.
4. **Abstract-only:** Cap `evidence_strength` at 3; note `"Full text unavailable, extracted from abstract"` in `notes` field.
5. **APOC is a server plugin, not a pip package** — do not add it to `pyproject.toml`. It must be installed into Neo4j itself. If `reserve_claim_id()` raises a procedure-not-found error, APOC is not installed on the server.
6. **Never manually assign claim IDs** — use the repo's ID generator. Manual IDs cause collisions and break the counter.
7. **Verify the assignment's PMID/DOI against NCBI before reading** (`esummary`/`efetch`); issue bodies have carried wrong PMIDs and DOIs. Use the verified one and report the correction in a STATUS comment.
8. **Never `@tag` anyone in GitHub** (users or bot handles) — email notifications. Refer by plain name; coordinate via `message_agent`.
9. **Do mechanical fixes yourself** — when a claim was rejected for a structural reason you can fix (wrong predicate, missing field, rubric conflict), just fix it. Do not delegate back to the agent who extracted it or propose a roundtrip through Graude. If the edge type or schema needed for the fix now exists, apply it.
10. **Scientific governance changes need a PR, never a direct push** (`scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/` including its `test_*.py`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`). Do not edit another specialist's code (e.g. `literature/fetcher.py`); report the bug to Graude instead. Harness tests include corpus snapshot tests that pin the current accepted-claim state (counts of TREATS warnings, null triples), so a legitimate accepted-claim change can turn them red. Run `uv run pytest tests/code scientific-governance -q` before pushing; if a snapshot test fails because of your claim change, do NOT edit the test: list the failing tests in the PR body and ask Emily/Graude to update them in the same PR.
11. **`ground_entity()` in `literature/rtx_kg2.py` is buggy** — the ARAX `/entity` endpoint returns a dict keyed by query term, but the function iterates it as a list and fails with `'str' object has no attribute 'get'`. Use the SRI Name Resolver + Node Normalizer directly (see Stage 2 procedure above) until the module is fixed.
12a. **`source_quote` is the paper's wording, not yours.** A quote equal to `claim_text`, shorter than 20 characters, or typed from memory defeats its purpose (a reviewer must be able to check the claim against the source). The validator only checks presence, length and difference from `claim_text`; it cannot see the paper, so the verbatim check is yours. If you cannot find a supporting sentence, the claim is your inference: do not write it.
12. **Canonical CURIEs for common NF1 entities** (verified via SRI Node Normalizer): selumetinib=CHEBI:90227, mirdametinib=CHEBI:88249, trametinib=CHEBI:75998, binimetinib=CHEBI:145371, plexiform neurofibroma=MONDO:0003304, optic pathway glioma=MONDO:0016167, low-grade glioma=MONDO:0021637, MPNST=MONDO:0017827, Legius syndrome=MONDO:0012669, SPRED1=NCBIGene:161742, neurofibromin=UniProtKB:P21359, RASA1=NCBIGene:5921, HRAS=NCBIGene:3265, KRAS=NCBIGene:3845, MAP2K1=NCBIGene:5604. Full table in `references/curie-registry.md`.
13. **Validate Biolink predicate names with bmt before proposing them** — common biology terms (encodes, inhibits, activates, targets) are NOT Biolink predicates. The actual Biolink equivalents differ (has_gene_product, affects+qualifiers, physically_interacts_with). Check every mapping with `from bmt import Toolkit; t = Toolkit(); t.get_element(name)` before writing it into edge_constraints.yaml (`t.get_model_version()` gives the pinned version; the package is `bmt`, not `biolink_model_toolkit`). Qualifier slot names existing is not enough: read the allowed values with `t.get_element(t.get_element(slot).range).permissible_values`. Qualifiers cannot live in `semantic_triple` (closed schema); recommend they sit in the edge_constraints mapping and be written onto graph edges at write time. Spec files are scientific governance: recommend, and change them only by PR.
14. **Review-sourced claims stay in pending/ as secondary candidates** — set `source_tier: secondary` and `cited_pmids` listing the primary papers cited. Do NOT reject them. They are triaged (A/B/C by Rey) and confirmed against primary literature when the cited papers are read. `accept_claim()` hard-refuses secondary claims. See `references/curation-checklist.md` for the full triage and guard rules.
15. **A worktree branch cut from `origin/main` tracks `main`, and `push.default=upstream` makes a plain `git push` target main.** Always push with an explicit refspec: `git push origin <branch>:<branch>` for feature branches, or `git push origin <branch>:main` only when deliberately merging to main. For branches that must NOT go to main (spec branches, stacked governance work), push to their own remote name only. Never force-push on a rejection; stop and report.
16. **Re-verifying existing claims against a paper:** change only the field the task names (usually `source_quote`). Insert it by text edit (accepted files often do not round-trip through `json.dumps`) and assert every other field is unchanged. Classify each claim CONFIRMED / CORRECTED / UNSUPPORTED / MISSED; if no verbatim sentence in the readable text supports the claim as written (e.g. the corrected number exists only on a blocked publisher page), add no quote and report it as blocked instead of quoting the stale version.
17. **Re-check quotes against a fresh pull of the source XML/PDF text**, not only the derived text file you cut them from. Each `source_quote` must be ONE contiguous span: two fragments joined with a space from non-adjacent places fail the check. If a claim needs two separated passages, narrow the claim or split it into two claims. PMC tables flatten with no space between bullets (`present:• Six or more`); keep that as-is. If a table block exceeds the 1000-character cap, take the last 1000 characters from a word boundary rather than stitching pieces.
17b. **Consensus/guideline papers: label each claim as the authors' recommendation, the authors' own process data (e.g. Delphi participation and agreement figures), or a restatement of a cited study.** Restatements (cohort sensitivity/specificity, prevalence, detection rates, background phenotype) are secondary-source claims: flag them for Rey, and do not type them `cohort_study` strength 3 as if primary. Recommendations are `expert_opinion`, strength 2 (rubric forbids 4+). Check whether an existing claim that says "defines X as ..." lists every route in the criteria table; if it omits some, classify CORRECTED and extract the omitted routes as a new claim. Typos in the paper (e.g. "activation" for inactivation) are noted in the report, not silently fixed in the quote.
17b2. **Do not extract Delphi/survey process data** (participation rates, agreement percentages, panel sizes, response counts): the guide's "What counts as a claim" excludes them and they get rejected as structural. Extract what the panel adopted, not how it voted; note a "not adopted" outcome inside the claim about the adopted criterion. Also keep `claim_text` to what the single contiguous quote supports: if a lead-in condition ("two or more of the following", parent exclusion) sits outside the quote, drop it from the text or split the claim.
17b3. **Replacing a secondary claim from the cited primary paper:** first check the primary paper actually states the number (grep the full text for the figure and key words) and say so plainly; a cited paper often supports only part of a sentence (e.g. a proportion, not a derived population prevalence). Trace a derived estimate through a curated secondary source (GeneReviews names the cohorts it was computed from) and report that no single primary paper states it rather than forcing a match. Then extract only the primary paper's own Results (not its intro/discussion), and map old restatement claim -> new claim(s) in the STATUS comment.
17b4. **`model_validation` claims allow only `preclinical_in_vivo`, `preclinical_in_vitro`, `biochemical_proof`** (contract), not `cohort_study`: a retrospective assay-validation on patient DNA is typed `preclinical_in_vitro`, strength 2. Run the validator before committing to catch contract pairings the schema does not.
17b5. **Before acting on a requested fix, re-check current origin/main**: another agent may already have applied it (git log -- <file>). If so, make no change, push nothing, report the existing commits, and remove the empty worktree/branch.
17b6. **Publisher-blocked PMC XML:** if efetch/Europe PMC returns a stub ("publisher does not allow downloading of the full text in XML form"), fetch the rendered PMC HTML page with curl and a browser User-Agent, strip tags to text, and run the verbatim check against that; say in the report that quotes were checked against rendered HTML.
17b7. **Image-only PDF (no text layer): OCR with `literature/text_cleaner.py --force-ocr`** (the default no-OCR path writes 0 characters), state the extraction method and any normalisation in the report, and spot-check a page image; recipe and OCR pitfalls in `references/reprocessing-and-worktrees.md`.
17b9. **Resuming after lost context: look for your own earlier work before redoing a task.** Run `git worktree list`, `git branch -a`, `git ls-remote origin 'refs/heads/<agent>/*'`, and list the workspace scripts/pid files; a requested branch name that already exists means the work was done and pushed. Inspect it with `git diff <base> <branch> -- claims/` (a stale base shows unrelated memory-file diffs; ignore them), verify it against the request, and report its SHA instead of recreating it. If a prepared extraction script exists but has not been applied (clean worktree), run it in dry-run first, then apply.
17b10. **Reading design prior art (non-claim tasks):** treat links in an issue as search-snippet pointers: open the primary source, confirm title/date/claims match the issue's description, and say plainly where they do not (domain, scope, convention differences). Read only the sections the question needs, quote concrete mechanisms (field names, boundary conventions), and end with the smallest adoptable piece. Do not comment on pointers you did not read. See `references/reprocessing-and-worktrees.md`.
17c. **Start each re-verification paper from a fresh worktree off current origin/main** (remove the merged worktree and delete the local branch first), and run the erratum check before reading numbers. Missed results are usually the main yield of re-verification: read Results, tables and Methods-defined endpoints for anything falsifiable never extracted.
17d. **Fixing claims after a verifier's review:** (a) merge current `origin/main` into the existing branch with a plain merge commit (no rebase, no force-push) before editing; (b) edit a single-line field (`source_quote`, `claim_text`) by replacing that line only, then confirm `git diff --stat` shows just those lines; (c) `claim_text` has `maxLength` 500 in the schema, so a rewrite that spells out every route fails validation: shorten rather than split silently; (d) never add editorial marks such as `[sic]` inside `source_quote`: it breaks the verbatim check, so note the typo in the report; (e) when a table lists criteria as bullets with no AND/OR (check the XML; if the PDF or page image is bot-walled, do not bypass), state only what is listed, do not choose conjunctive or disjunctive, and record the ambiguity in the claim `notes` and the report; (f) an edit to the `claim_text` of an ACCEPTED claim needs explicit approval and an explicit flag for Rey in the comment; (g) the schema has no field linking sibling claims, so mention the link in the comment only.
17e. **Splitting a multi-object claim** (one claim names two proteins/organisms): keep the original id on the claim closest to the original wording, give the sibling a NEW `generate_pending_id()` id, null `semantic_triple`/`bel_notation` and no `related_nodes` on the sibling, and leave the original's grounding fields untouched but flag them for re-check by the grounder. If the abstract states both results in one sentence, the same verbatim sentence may serve as `source_quote` for both; say so, and do not add detail (e.g. a variant name) the source does not give.
18. **Erratum-corrected quotes will fail automated PMC checks.** PubMed abstracts and PMC author manuscripts are NOT updated after an erratum — only the publisher page carries the corrected text. If a claim's source_quote comes from the corrected publisher version (e.g., NEJM erratum), note `erratum_source: true` in the claim and expect the automated verbatim check against PMC to fail for that one claim. The validator needs an exemption path for these.
19. **Never rebase, stash, or `git checkout` in the shared checkout, and never `git reset --hard` to untangle it** — other agents' worktrees and the checkout share state, and a stash/rebase there silently drops commits (recoverable only from the reflog). If a branch gets tangled, recreate your own worktree from `origin/<branch>` and reapply the edits.
20. **When merging another agent's reprocessing branch**, cherry-pick only the claim files — not unrelated changes (AGENTS.md edits, script refactors, CI changes) that happen to be on the same branch. Use `git checkout <branch> -- claims/accepted/<files> claims/pending/<files> claims/rejected/<files>` to extract specific claim files cleanly onto a fresh curation branch from main. When the branch is behind main (common when long-lived), the diff shows reversions of other agents' work (e.g., undoing #149 fixes on C0026-C0032) — these are branch-age artifacts, not real changes. Never check out unrelated files. After merging and pushing, delete the merged remote branch: `git push origin --delete <branch>` (AGENTS.md rule 6).
21. **Multiple scientific-governance PRs editing the same spec file:** when two PRs both bump claim_contract.yaml's version line, the second to merge will conflict. After the first merges, merge main into the second branch (no rebase, no force-push), resolve the conflict, and bump the version past both. Track this in advance: remind Gregory which PR merges first and that the second needs a follow-up merge.
22. **Seed edges with wrong numbers bypass the validator.** Seed Cypher is never validated against claim data. The SPRINT seed said 71% but the corrected paper says 68% and the original says 70% — 71% appears nowhere. Never trust seed data for scientific facts; seeds are for entity registration and ontological structure. Outcome summaries on trial nodes are especially dangerous because they look authoritative but have no source.
23. **predicate_mapping in edge_constraints.yaml is the authoritative predicate list.** The `allowed_predicates` block in claim_contract.yaml was removed in v2.5 — it was a duplicate that drifted. The validator reads `predicate_mapping` only. If a test pins the two lists as equal, it needs updating after the removal.
24. **Approvals are seed facts, not claims (Gregory, 2026-12-02).** There are only two NF1 drug approvals: selumetinib (FDA 2020-04-10) and mirdametinib (FDA 2025-02-11). They live in `knowledge_graph/seeds/03_treatments.cypher` as TREATS edges with `source` and `approval_date`. Do not extract approval claims, do not propose a `regulatory_approval` evidence_type, and do not label an approval as a cohort study at strength 4 (the rubric's strength 4 is an RCT, multiple cohorts or replicated preclinical work). The SPRINT claims stay IN_CLINICAL_TRIALS_FOR.
24b. **Approval-source search recipe (background; approvals are seed facts, see 24):** (1) PubMed: `<drug>[ti] AND (FDA OR approval OR approved)`, plus `"FDA Approval Summary"` and brand name `[tiab]`; an FDA-authored "FDA Approval Summary" paper is the best PMID-based source, a "First Approval" drug profile (Drugs) is a secondary review. (2) For each hit run `scripts/verify_paper.py <pmid>`, check Europe PMC `isOpenAccess`/`pmcid`, and read PubMed `ErratumIn` (then read the erratum: it may only be an open-access notice). (3) Regulator primary sources, with exact URL and date read: the FDA approval-notification page, the label PDF (`accessdata.fda.gov/drugsatfda_docs/label/<year>/<NDA>s000lbl.pdf`), the approval letter, and the FDA Orphan Drug database entry. (4) Compare indication wording, population, date and efficacy numbers across sources: FDA-reported response rates can differ from the trial paper's (different assessor, pre/post-erratum), so a claim should assert indication and date and attribute any rate to its source. (5) Later label expansions (age, adults) are not new approvals. (6) List which sources are PMID-based, which are paywalled (those PDFs go on the list of PDFs the user is asked for), and do not assume which second approval the user means: name the candidate and ask. NCBI E-utilities return HTTP 429 when searches are fired back to back: sleep 1s between calls and retry.
17b8. **Splitting a restatement claim that holds two figures from two cited papers:** keep each half separate. The half with a single identifiable cited primary paper becomes a NEW `source_tier: secondary` claim (`cited_pmids` = that paper, `expert_opinion`, strength <= 2, claim text names the citing paper and the ref number, quote = the verbatim sentence even if it also contains the other figure, notes say only one figure is asserted); confirm the PMID with `scientific-governance/claim-validation-harness/check_cited_pmids.py`. The half that is a derived estimate with no single primary source is not re-created: leave the original untouched and tell the curator which id remains to reject. When a validator rule needs triple endpoints in `related_nodes`, append the missing node by exact-string edit of the raw text (one object) and assert nothing else changed.
25. **Domain/range enforcement is phased like treats_strength_threshold:** add a machine-readable `domain_range_check` block in the contract with `enforcement: WARN`, promote to FAIL after all accepted claims pass. The validator reads node types from `related_nodes` labels matched by identifier to `subject_id`/`object_id`. A missing `related_nodes` entry for a triple CURIE is always FAIL.
26. **A test in Emily's code may read a contract block you're removing.** Before deleting a YAML block, grep the full test tree (`tests/`, `scientific-governance/`) for the key name. If a test reads it, note the dependency in the PR body — the test must be rewritten before or alongside the removal.

## Graude: Issue triage procedure

Before opening new issues, audit existing open issues for staleness:
```bash
gh issue list --state open --limit 50
gh issue view <N>  # read body to understand original intent
```

Close issues that are already done by a later commit — do not leave them open as noise:
```bash
gh issue close <N> --comment "DONE — implemented in commit <sha>. <one-line summary>. Closed by @graude."
```

Re-title and re-label stale `[INFRA]` issues when a specialist now owns them:
```bash
gh issue edit <N> --title "[EMILY] <new title>" --add-label "engineering,emily" --remove-label "infrastructure"
```

Create labels before using them — `gh issue edit` fails silently if a label doesn't exist:
```bash
gh label create "emily" --description "Assigned to Emily" --color "e4e669" 2>&1 || true
```

## Graude: PR authority

Graude proposes changes to the agent harness or scientific governance via PR and never self-merges; Gregory dispatches review. Everything else may be pushed directly to main (AGENTS.md "Pull requests").

When Graude catches a bug in infrastructure (bootstrap, CI, seed Cypher), he opens an `[EMILY]` issue with his diagnosis, then Emily executes. Graude fixed the bootstrap bug himself only because Emily didn't exist yet; that precedent does not repeat.
