# Rey's Curation Checklist — Detailed Decision Guide

## Common rejection patterns (from production curation rounds)

### Edge constraint violations

| Pattern | Example | Why it's wrong | Fix |
|---------|---------|----------------|-----|
| Retired ASSOCIATED_WITH | Any Gene→Phenotype/Disease | ASSOCIATED_WITH retired in v2.0 | Use GENE_ASSOCIATED_WITH_CONDITION |
| Disease→Phenotype without HAS_PHENOTYPE | NF1 disease → café-au-lait | Old ASSOCIATED_WITH didn't allow Disease as source | Use HAS_PHENOTYPE |
| Positive predicate on negative result | ACTIVATES for "does NOT stimulate" | Misrepresents biology | Same predicate + result_polarity="negative" (if object is at correct granularity); claim-only if variant-level object needed |
| Predicate contradicts claim_text | ACTIVATES for "does not activate" | Directly wrong | Same predicate + result_polarity="negative" |
| TREATS at strength < 4 | SPRINT claims at strength 3 | Spec says TREATS >= 4 | Use IN_CLINICAL_TRIALS_FOR |
| Summary safety on TREATS edge | C0017 toxicities as TREATS | Safety ≠ treatment | Claim-only (no direct edge); specific AEs use HAS_ADVERSE_EVENT |
| Predicate not in predicate_mapping | Any unlisted predicate | Validator rejects | Check edge_constraints.yaml predicate_mapping (authoritative; allowed_predicates removed from contract in v2.5) |

### Missing required nodes

- `phenotype_association` requires both Phenotype AND Disease in related_nodes
- `genetic_association` requires Phenotype (Gene or Mutation captured in semantic_triple)
- `molecular_function` requires Gene AND Protein
- If a Protein node is added solely to satisfy the contract but isn't referenced in the claim, note the spec concern but accept (the contract needs updating, not the claim)

### Rubric inconsistencies

- `biochemical_proof` is only in allowed_evidence_types for strength 5 — abstract-only claims capped at 3 must use `preclinical_in_vitro` instead
- `expert_opinion` is forbidden at strength ≥4
- Phase 2 single-arm trials are `cohort_study` at strength 3, NOT strength 4 (no randomized control = not RCT)
- **TREATS requires evidence_strength >= 4** (validator-enforced). Claims with strength < 4 must use IN_CLINICAL_TRIALS_FOR. All SPRINT claims are strength 3, so they use IN_CLINICAL_TRIALS_FOR.

### Domain/range violations

The validator enforces that subject and object node types (from `related_nodes` labels) match the predicate's `from`/`to` in edge_constraints.yaml. When a violation is found, decide: change the predicate, or change the object/subject CURIE?

| Violation | Decision pattern |
|-----------|------------------|
| Gene used where Mutation required (CAUSES) | Change predicate to GENE_ASSOCIATED_WITH_CONDITION — the claim describes a gene-level association, not a specific variant. Only use CAUSES with an actual Mutation CURIE (HGVS). |
| Gene used where Protein required (ACTIVATES/INHIBITS) | Change object to Protein CURIE (UniProt) — the claim describes protein function, the Gene CURIE was an extraction error. |
| Gene CURIE labelled Mutation in `related_nodes` (C0026-type) | The triple is fine (GENE_ASSOCIATED_WITH_CONDITION accepts Gene); the label is wrong. Drop the entry if a Gene entry with the same CURIE exists, else relabel to Gene. A Mutation node needs a variant CURIE. |
| Triple endpoint missing from `related_nodes`, or its label outside the predicate's `from`/`to` | Add the entry with the right label (Protein for a UniProt object). Dry-run before pushing: for each accepted claim with a triple, map `related_nodes` identifier -> labels; the endpoint CURIE must have exactly one label, in `edge_types[predicate].from/to`. |
| Multi-object claim ("stimulates X AND Y") | Do NOT split if it is one experimental finding in one sentence. Keep the more disease-relevant object (human > yeast) in the triple; second object stays in `related_nodes` as context. Split only when the objects are truly independent findings. |

### Grounding failures

- Fabricated CURIEs (e.g., `HGNC:karyotype:t(1;17)`) with no canonical ontology backing
- Pipe-delimited multi-CURIEs in object_id — schema expects single CURIE string
- Self-referential triples (subject and object are the same entity)
- Gene CURIEs used for Mutation nodes — acceptable as class-level workaround, note it

### bel_notation vs predicate

`-|` in BEL is a causal decrease. A `bel_notation` written for TREATS (`a(drug) -| path(disease)`) overstates an IN_CLINICAL_TRIALS_FOR claim at strength 3 and BEL has no trial relation: propose a non-directional association (`--`) or null, and leave the decision to Rey. The contract does not require BEL for claim-only claims.

## Claim-only representation (issue #137)

Accepted claims MAY have `semantic_triple: null` and `graph_representation: "claim_only"`. These get Layer 2 (HAS_SUBJECT/HAS_OBJECT) but no Layer 1 coalesced direct edge. Valid for:

- **Measured clinical outcomes:** PFS, pain scores, QoL, motor function, range of motion
- **Summary safety profiles:** "most common AEs were..." (C0017), dose reductions/discontinuations (C0018)
- **Null statistical findings:** "no correlation between X and Y" (C0016)
- **Natural-history observations** without a suitable predicate

Claim-only claims are NOT on any drug-disease edge. Stan counts them only within their own category. Kim writes them as Claim nodes with HAS_OBJECT edges to each entity in `related_nodes` — no HAS_SUBJECT/HAS_OBJECT distinction (no directional relationship is asserted). **Kim's writer must read `related_nodes` (not `semantic_triple`) for claim-only claims** — the current writer derives HAS_SUBJECT/HAS_OBJECT from `semantic_triple`, which is null for claim-only claims. Skip Layer 1 entirely.

**HAS_ADVERSE_EVENT** (biolink:has_adverse_event, Drug → Phenotype/Disease) is for INDIVIDUAL adverse-event claims with specific incidence rates (e.g., "acneiform rash in 15/50 patients"). Summary toxicity profiles stay claim-only.

**Distinguishing claim-only from forgot-its-edge:** `graph_representation` must be explicitly `"claim_only"` when semantic_triple is null and status is accepted. `related_nodes` must be non-empty.

## Mutant-specific / variant-level claims

Claims about specific mutant proteins (e.g., "NF1 GRD does NOT stimulate oncogenic H-rasVal-12") stay claim-only and ungrounded until variant-level protein nodes exist. The problem is object granularity — gene-level CURIEs (NCBIGene:3265 for HRAS) don't distinguish wild-type from mutant. Grounding them on gene CURIEs with result_polarity=negative would create false contradictions with positive wild-type claims (C0032). These ARE directional refutations (result_polarity=negative is correct), but cannot be represented until ProteinVariant nodes are built.

Multi-object claims ("does not stimulate H-rasVal-12 AND RAS2Val-19") must be split — one triple, one object. Dirk splits at extraction.

## Disease→Phenotype associations

Use `HAS_PHENOTYPE` (biolink:has_phenotype) for Disease→Phenotype edges. This replaces the old workaround of using ASSOCIATED_WITH with Disease as source (which was technically invalid under the old constraints but accepted for semantic correctness).

## Review-sourced claims (source_tier: secondary)

Claims from review articles stay in `claims/pending/` with `source_tier: secondary` and `cited_pmids` listing the primary papers the review cites. They are NOT rejected — they are candidates for confirmation against primary literature.

Guards (the accept_claim gate is the hard safety net):
- `accept_claim()` refuses any claim with `source_tier: secondary`
- Otto does not ground secondary claims
- Rey skips secondary claims during batch curation
- Kim does not write secondary claims to Neo4j
- Stan does not count secondary claims in N or confidence scores

Strength cap: 2 (expert_opinion). The review author is restating another study's data.

`expert_opinion` is allowed for ANY claim_type when `source_tier: secondary` — it overrides the per-type `allowed_evidence_types` list. A drug_response claim from a review is expert_opinion about drug response, not a cohort_study. Primary claims still enforce the per-type list.

Triage: Rey scores secondary claims A/B/C in batches of 20-30:
- **A**: corroborates weak evidence (N_effective < 3), fills a graph gap, clinically central, or contradicts an existing accepted claim
- **B**: new but peripheral
- **C**: low-consequence detail (stays as candidate until something changes)

A-priority papers get issues through the verified filing path. B promotes when the queue is short or 2+ B claims cite the same paper. Score is recorded on the paper issue, not on the claim JSON.

Confirmation: when the cited primary paper is read and its claims are grounded, Archie matches the secondary claim_text to the primary claims' grounded triples. Confirmed secondaries become annotations on the primary claim. Multi-primary synthesis claims (confirmed_by lists 2+ primaries) may become first-class claims at Rey's discretion.

## Using reject_claim() and accept_claim()

Always use the atomic functions in `scripts/reserve_claim_id.py` — never manually set claim_id or move files:

```python
from neo4j import GraphDatabase
from scripts.reserve_claim_id import reject_claim, accept_claim

driver = GraphDatabase.driver('bolt://localhost:7687', auth=('neo4j', 'nf1swarm'))
with driver.session() as session:
    # Reject: assigns R#### atomically, moves to claims/rejected/
    rid = reject_claim(pending_id, session, 'structural', 'reason text')
    # Accept: assigns C#### atomically, moves to claims/accepted/
    cid = accept_claim(pending_id, session, curated_by='rey', curation_date='2026-12-02')
driver.close()
```

`accept_claim()` requires `curated_by` (string) and `curation_date` (YYYY-MM-DD string from `date +%F`). Omitting them raises TypeError.

If Neo4j auth fails, do NOT hand-assign IDs. Report the blocker and wait for the password to be fixed. The Neo4j password is `nf1swarm` (confirmed in `.hermes/context.md`).

**Critical staging rule:** `reject_claim()` moves files on the filesystem (pending → rejected), but git does not see the deletion until you stage it. Always `git add claims/rejected/ claims/pending/` together — never stage just the new directory. Staging only `claims/rejected/` creates duplicates where the same claim exists in both folders.

## Correcting accepted claims

When an accepted claim has a factual error (e.g., wrong number due to a published erratum), edit in place with an audit trail — no need to cycle through pending:

1. Fix `claim_text` in the JSON.
2. Add the correction source (e.g., erratum PMID) to `supporting_dois`.
3. Append a dated CORRECTION note to `notes` with: what changed, the source, who verified.
4. Update the Neo4j Claim node (`claim_text` and `notes`) in the same commit.
5. Commit as `fix(C####): <what changed> per <source>`.

## Drug node schema

Drug nodes in node_schemas.yaml require `name` and optionally carry `chembl_id` (ChEMBL) and `chebi_id` (ChEBI). Claims use ChEBI CURIEs from RTX-KG2 (e.g., CHEBI:90227 for selumetinib), so the graph writer needs `chebi_id` on the Drug node — not the same as `chembl_id`. node_schemas.yaml is under `scientific-governance/scientific-claim-rules/` (CODEOWNERS-protected), so adding properties is a TCB PR.

## Seed edge management

Seeds hold entity nodes and both ontological edges (ENCODES, PART_OF) and rare empirical edges that Gregory places there directly (drug approvals for NF1's two approved drugs). Do NOT propose moving empirical edges to claims unless Gregory asks — he decided rare facts go in seeds to avoid spec overhead.

Do NOT delete empty edges or change seeds without Gregory's approval. When a migration empties a direct edge (n_claims=0), the edge may come from migration 008 (not necessarily the seed). Gregory decides what the interim graph shows.

## Derived prevalence estimates

When a review cites a prevalence figure that no single primary paper states (derived from multiple cohort fractions), that figure cannot be a lead — it has no single cited_pmid. Split the claim: the half that cites a real primary paper becomes source_tier secondary with cited_pmids; the derived-estimate half is rejected as structural (no primary source). Trace the derivation through curated secondary sources (GeneReviews) and report which cohort papers the estimate was computed from.

## Ambiguous table connectors

When a consensus paper lists criteria as bullets with no explicit AND/OR connector, accept a claim that neutrally states "the table lists" the criteria without asserting conjunction or disjunction. Record the ambiguity in notes. Only tighten when a human with the PDF confirms the connector — Gregory reads the layout and reports whether the lead-in governs both bullets conjunctively. When confirmed, update claim_text to say "require both" and append the confirmation date and source to notes.

## Consensus/expert opinion claims

Delphi consensus recommendations (e.g., Legius 2021 diagnostic criteria) are verifiable against the source document, even though they're not "falsifiable" in the strict experimental sense. Accept them as `phenotype_association` with `expert_opinion` at strength 2. The "falsifiable" rule targets vague claims like "NF1 is important", not specific diagnostic criteria.

**Delphi process statistics are NOT claims.** Participation rates ("89% of panelists responded"), agreement percentages ("76% agreed"), and consensus-process outcomes describe how the panel voted, not NF1 biology. Reject as `structural` — no node or edge type can carry them. The diagnostic criteria the Delphi produced ARE valid claims; the methodology is not.

**Claim_text must not assert more than its source_quote supports.** When splitting a multi-criterion claim (e.g., 7 criteria into 6 + 1), the split claim's text should say only what its quote says. Context from a lead-in sentence that isn't in the quote (e.g., "two or more required", "for individuals without a parent with NF1") belongs in the notes field with a pointer to the sibling claim whose quote covers it, not in claim_text.

## Scaling to 10x claim volume

Three bottlenecks and fixes for high-throughput curation:

1. **Manual claim-by-claim review** → batch auto-pass for structurally valid claims whose (subject_id, predicate, object_id) matches an existing accepted triple from the same PMID. Spot-check 20% sample. Script: `scripts/batch_prescreen.py`.
2. **Serial grounding** → grounding cache (entity name + node label → CURIE). Cache hits skip RTX-KG2. Store in `data/grounding_cache.json` or SQLite.
3. **Rejection-rework loops** → pre-flight validation before claims enter pending/. Dirk runs the full validator + domain/range checks on each claim JSON before committing. Script: `scripts/preflight_check.py`.

## Functional complementation claims

Claims describing genetic complementation ("expression of X suppresses the phenotype of Y mutants") are claim-only — no existing predicate captures complementation correctly. ACTIVATES is wrong (complementation ≠ enzymatic activation). HOMOLOGOUS_TO captures sequence similarity but not functional substitution. When complementation claims accumulate (ClinVar/model organism data), revisit adding a complementation predicate.

## Yeast / model-organism entities in related_nodes

Yeast genes (e.g., IRA1 NCBIGene:852437, IRA2 NCBIGene:854073) have no HGNC id and cannot be Gene nodes under the current schema (issue 28). Keep them in `related_nodes` (the claim JSON is the source of truth) but the graph writer skips missing nodes with a warning. The writer should MATCH by CURIE, create HAS_OBJECT if found, log a warning if not, and continue — no error, no skip of the whole claim. When organism-tagged nodes are built, the writer re-processes.

## Related_nodes unique identifier rule

Each CURIE in a claim's `related_nodes` must appear at most once with one label. A CURIE labelled both Gene and Mutation makes domain/range ambiguous. The validator FAILs this (always, not phased). When fixing: drop the duplicate Mutation entry if a Gene entry with the same CURIE exists, else relabel to Gene.

## Accepting claim-only claims (with accept_claim())

When accepting a claim-only claim (semantic_triple null), the pending file often lacks `graph_representation` and `related_nodes`. The validator requires both for accepted claim-only claims:

1. Set `graph_representation: "claim_only"` on the claim JSON.
2. Add `related_nodes` with at least the key entities the claim references (Gene, Disease, Phenotype, Protein). Without `related_nodes`, the validator FAILs ("claim_only requires non-empty related_nodes").
3. Run the validator before committing — `accept_claim()` only assigns the ID and moves the file; it doesn't validate.

## Post-history-rewrite cleanup

When main's history is rewritten (squash-merge rewrites for accurate authorship, force-push), every local branch and worktree must be reset — never `git pull` or `git merge origin/main` into old history. The right sequence:
1. `git fetch origin` (safe, no merge)
2. Remove any worktree based on old main: `git worktree remove ~/repos/nf1-swarm-rey`
3. Create a fresh worktree: `git worktree add ~/repos/nf1-swarm-rey -b curation/... origin/main`
4. If a feature branch is based on old main, recreate it from new origin/main and re-apply changes.

After `git pull --rebase`, check for duplicate files in both `claims/pending/` and `claims/accepted/`. The rebase can restore old pending copies of claims that were already moved to accepted. Remove the stale pending copies — the accepted versions with `status=accepted` and `curated_by=rey` are authoritative.

## Merging a paper reprocessing branch

When Dirk reprocesses a paper (adds source_quotes, extracts missed claims), merge to main as a curation commit:

1. Create a fresh worktree from main: `git worktree add ~/repos/nf1-swarm-rey -b curation/rey-<paper> origin/main`
2. Cherry-pick only claim files: `git checkout origin/dirk/<branch> -- claims/accepted/ claims/pending/ claims/rejected/` (omit non-claim files like AGENTS.md, scripts, etc.)
3. Review each accepted-claim edit: wording changes must make the claim MORE accurate (not less), and the new text must be supported by the quote. Common acceptable changes: narrowing scope to match what the quote says, qualifying definitive language when the source has multiple routes, adding source_quote. Unacceptable: expanding claims beyond what the quote covers, changing meaning.
4. New pending claims: quick sanity check — no "data not shown" claims, strength assignments correct (2 for n≤10 subgroups/null results, 3 for quantitative results with CIs), no Delphi/process statistics masquerading as biology claims.
5. Source_quotes on rejected files: **KEEP.** An accurate quote documents what the paper said, regardless of the structural rejection reason. It is useful if the claim is ever resurrected with a new predicate.
6. Validate, commit, push to main. Stage all claim directories together.
7. Delete the merged remote branch: `git push origin --delete dirk/<branch>` (AGENTS.md rule 6).
8. Dirk classifies each claim as CONFIRMED / CORRECTED / UNSUPPORTED / MISSED. Archie independently verifies quotes and spot-checks numbers. Rey reviews both STATUS comments and decides.

## CodeRabbit PR review handling

When CodeRabbit reviews your PR (state: Finished), handle it immediately:

1. Read each inline finding on GitHub (get comment IDs via `gh api repos/<owner>/<repo>/pulls/<N>/comments --jq '.[] | {id, path, line, body: .body[:200]}'`).
2. **Verify against current code** before replying — `grep` the validator or relevant file to confirm whether the finding is real. Never dismiss a finding without checking.
3. Reply inline under each thread with `[Rey]` prefix using `gh api repos/<owner>/<repo>/pulls/<N>/comments -X POST -f body="..." -F in_reply_to=<id>`. Do NOT resolve threads. Do NOT post commands to CodeRabbit.
4. For each finding, decide: (a) fix it in this PR, (b) acknowledge as by-design (spec-only PRs often have valid findings about validator code that doesn't exist yet — say so and name who implements), or (c) explain why it doesn't apply.
5. Post one PR-level comment listing all outside-diff findings with dispositions (even if 0).
6. One push per PR for any fixes. If no fix needed, no push.

## TCB spec changes (Trusted Configuration Bundle)

Spec changes to protected files (`scientific-governance/scientific-claim-rules/`, `claims/schema.json`) follow the TCB process:

1. Work on a named branch (e.g., `tcb/biolink-predicates-polarity`), never directly on main.
2. Rey writes the spec (YAML changes to claim_contract.yaml, edge_constraints.yaml). Emily adds code (validator, schema.json). Kim writes migrations.
3. Gregory approves and merges the PR. No agent self-merges TCB changes.
4. When stacking branches (e.g., `tcb/source-tier` based on `tcb/biolink-predicates-polarity`), create from the parent branch but push to its OWN remote branch — never push to the parent.
5. Bump version and last_reviewed date on every spec change. Get today's date from `date +%F` in the shell — NEVER type a date from memory (this error has recurred: typed 2026-12-19, 2026-12-01 when actual dates were 2026-11-29, 2026-11-30).
6. When writing spec for a design issue, state decisions with reasons and list exact changes for each downstream agent (Emily: validator/schema, Kim: migration, Otto: re-grounding). The commit message is the spec summary — make it complete enough that Gregory can review without reading the diff.
7. When a spec change would break existing accepted claims (e.g., TREATS threshold), use a phased rollout: Phase 1 (Emily) adds schema fields and enforces the new rule as WARN (not FAIL). Phase 2 (Otto) re-grounds the affected accepted claims. Phase 3 (Kim) runs the graph migration. Phase 4 (Emily) promotes the rule to FAIL. Write the enforcement level as a machine-readable field (`enforcement: WARN`) so the validator reads it, not prose. List the exact accepted-claim changes in the PR body so Gregory sees them.
7b. When adding a new validator check (e.g., domain_range_check), write a machine-readable contract block with an `enforcement` field (WARN or FAIL), following the same pattern as `treats_strength_threshold`. This allows Emily to read the enforcement level from the contract instead of hardcoding it. Include `applies_to` (which statuses are checked) and `missing_related_node` behavior.
8. When a spec block needs both sides of a merge conflict (independent features landing on the same file), keep BOTH — resolve by concatenating in logical order, not by picking one side. Bump version past both contributors.

## Batch curation commit message format

```
curation(rey): accept N, reject M claims — <paper short name>

Batch 1 (Paper, PMID, issue #N):
  Accepted: C####-C#### (count)
  Rejected: C#### (reason summary)

Co-authored-by: Gregory Way <gregory.way@gmail.com>
```
