# Rey's Curation Checklist — Detailed Decision Guide

## Common rejection patterns (from production curation rounds)

### Edge constraint violations

| Pattern | Example | Why it's wrong | Fix |
|---------|---------|----------------|-----|
| Retired ASSOCIATED_WITH | Any Gene→Phenotype/Disease | ASSOCIATED_WITH retired in v2.0 | Use GENE_ASSOCIATED_WITH_CONDITION |
| Disease→Phenotype without HAS_PHENOTYPE | NF1 disease → café-au-lait | Old ASSOCIATED_WITH didn't allow Disease as source | Use HAS_PHENOTYPE |
| Positive predicate on negative result | ACTIVATES for "does NOT stimulate" | Misrepresents biology | Same predicate + result_polarity="negative" (if object is at correct granularity); claim-only if variant-level object needed |
| Predicate contradicts claim_text | ACTIVATES for "does not activate" | Directly wrong | Same predicate + result_polarity="negative" |
| Summary safety on TREATS edge | C0017 toxicities as TREATS | Safety ≠ treatment | Claim-only (no direct edge); specific AEs use HAS_ADVERSE_EVENT |
| Predicate not in predicate_mapping | Any unlisted predicate | Validator rejects | Check edge_constraints.yaml predicate_mapping (authoritative; allowed_predicates removed from contract in v2.5) |

### Missing required nodes

- `phenotype_association` requires both Phenotype AND Disease in related_nodes
- `genetic_association` requires Phenotype (Gene or Mutation captured in semantic_triple)
- `molecular_function` requires Gene AND Protein
- If a Protein node is added solely to satisfy the contract but isn't referenced in the claim, note the spec concern but accept (the contract needs updating, not the claim)

### Rubric inconsistencies

The rubric (`evidence_rubric.yaml`) is guidance: a pairing that breaks it is a WARN, promoted to FAIL after a curator review of the accepted claims confirms their strength and type pairings.

- Strength 5 needs independent replication (two or more independent studies showing the same result), not an evidence type; `ECO:0000181` is allowed at strength 4
- `ECO:0000180` (clinical study evidence) is allowed at strengths 2 to 5; you assign the strength from study quality
- `ECO:0000034` (author statement without traceable support) is allowed only at strengths 1 and 2
- Phase 2 single-arm trials are `ECO:0000180` at strength 3, NOT strength 4 (no control arm)
- Abstract-only claims are capped at 3

### Domain/range violations

The validator enforces that subject and object node types (from `related_nodes` labels) match the predicate's `from`/`to` in edge_constraints.yaml. When a violation is found, decide: change the predicate, or change the object/subject CURIE?

| Violation | Decision pattern |
|-----------|------------------|
| Gene used where Mutation required (CAUSES) | Change predicate to GENE_ASSOCIATED_WITH_CONDITION — the claim describes a gene-level association, not a specific variant. Only use CAUSES with an actual Mutation CURIE (HGVS). |
| Gene used where Protein required (ACTIVATES/INHIBITS) | Change object to Protein CURIE (UniProt) — the claim describes protein function, the Gene CURIE was an extraction error. |
| Gene CURIE labelled Mutation in `related_nodes` (C0026-type) | The triple is fine (GENE_ASSOCIATED_WITH_CONDITION accepts Gene); the label is wrong. Drop the entry if a Gene entry with the same CURIE exists, else relabel to Gene. A Mutation node needs a variant CURIE. |
| Triple endpoint missing from `related_nodes`, or its label outside the predicate's `from`/`to` | Add the entry with the right label (Protein for a UniProt object). Dry-run before pushing: for each accepted claim with a triple, map `related_nodes` identifier -> labels; the endpoint CURIE must have exactly one label, in `edge_types[predicate].from/to`. |
| Multi-object claim ("stimulates X AND Y") | One context per claim: a sentence that covers two organisms or constructs is split into two claims at extraction (DESIGN.md A5); send an unsplit one back to Dirk. |

### Grounding failures

- Fabricated CURIEs (e.g., `HGNC:karyotype:t(1;17)`) with no canonical ontology backing
- Pipe-delimited multi-CURIEs in object_id — schema expects single CURIE string
- Self-referential triples (subject and object are the same entity)
- Gene CURIEs used for Mutation nodes — acceptable as class-level workaround, note it

### bel_notation vs predicate

`-|` in BEL is a causal decrease. A `bel_notation` written for TREATS (`a(drug) -| path(disease)`) overstates a strength-3 trial claim and BEL has no trial relation: propose a non-directional association (`--`) or null, and leave the decision to Rey. The contract does not require BEL for claim-only claims.

## Claims without a triple (claim-only, issue #137, DESIGN.md A7)

A claim MAY have `semantic_triple: null`; its entities are then in `related_nodes`, which must be non-empty. The claim holds no instruction about how it enters the graph. A null triple after a `grounded` event in `curation_history` is by design; before that event the claim is simply not grounded yet. Valid for:

- **Measured clinical outcomes:** PFS, pain scores, QoL, motor function, range of motion
- **Summary safety profiles:** "most common AEs were..." (C0017), dose reductions/discontinuations (C0018)
- **Null statistical findings:** "no correlation between X and Y" (C0016)
- **Natural-history observations** without a suitable predicate

Claim-only claims are NOT on any drug-disease edge. Stan counts them only within their own category. Kim writes them as Claim nodes with HAS_OBJECT edges to each entity in `related_nodes` — no HAS_SUBJECT/HAS_OBJECT distinction (no directional relationship is asserted). **Kim's writer takes the claim-only path when `semantic_triple` is null**: it reads `related_nodes`, not the triple.

**HAS_ADVERSE_EVENT** (biolink:has_adverse_event, Drug → Phenotype/Disease) is for INDIVIDUAL adverse-event claims with specific incidence rates (e.g., "acneiform rash in 15/50 patients"). Summary toxicity profiles stay claim-only.

**Distinguishing claim-only from forgot-its-edge:** a grounded or accepted claim with a null triple needs non-empty `related_nodes` (the validator FAILs otherwise); a pending claim with a null triple and no `grounded` event is just not grounded yet.

## Mutant-specific / variant-level claims

Claims about specific mutant proteins (e.g., "NF1 GRD does NOT stimulate oncogenic H-rasVal-12") stay claim-only and ungrounded until variant-level protein nodes exist. The problem is object granularity — gene-level CURIEs (NCBIGene:3265 for HRAS) don't distinguish wild-type from mutant. Grounding them on gene CURIEs with result_polarity=negative would create false contradictions with positive wild-type claims (C0032). These ARE directional refutations (result_polarity=negative is correct), but cannot be represented until ProteinVariant nodes are built.

The mutant, construct and organism are recorded as context on the claim (DESIGN.md A5), not as new node types.

Multi-object claims ("does not stimulate H-rasVal-12 AND RAS2Val-19") must be split — one triple, one object. Dirk splits at extraction; a sentence that covers two contexts is split into two claims.

## Disease→Phenotype associations

Use `HAS_PHENOTYPE` (biolink:has_phenotype) for Disease→Phenotype edges. This replaces the old workaround of using ASSOCIATED_WITH with Disease as source (which was technically invalid under the old constraints but accepted for semantic correctness).

## Review-sourced claims (source_tier: secondary)

Claims from review articles live in `claims/secondary/` with `source_tier: secondary` and `cited_pmids` listing the primary papers the review cites. They are NOT rejected and are excluded from graph and README stats — they are candidates for confirmation against primary literature.

Guards (the accept_claim gate is the hard safety net):
- `accept_claim()` refuses any claim with `source_tier: secondary`
- Otto does not ground secondary claims
- Rey skips secondary claims during batch curation
- Kim does not write secondary claims to Neo4j
- Stan does not count secondary claims in N or confidence scores

Strength cap: 2, and `evidence_type` is `ECO:0000033` (author statement supported by traceable reference). The review author is restating another study's data.

`ECO:0000033` is on the allowed list of every claim_type, and the validator checks both directions: a secondary claim must carry it, and no other claim may. A drug_response claim from a review is an author statement with a traceable reference, not a clinical study. Primary claims still enforce the per-type list.

Triage: Rey scores secondary claims A/B/C in batches of 20-30:
- **A**: corroborates weak evidence (N_effective < 3), fills a graph gap, clinically central, or contradicts an existing accepted claim
- **B**: new but peripheral
- **C**: low-consequence detail (stays as candidate until something changes)

A-priority papers get issues through the verified filing path. B promotes when the queue is short or 2+ B claims cite the same paper. Score is recorded on the paper issue, not on the claim JSON.

Confirmation: when the cited primary paper is read and its claims are grounded, Archie matches the secondary claim_text to the primary claims' grounded triples. Confirmed secondaries become annotations on the primary claim. Multi-primary synthesis claims (confirmed_by lists 2+ primaries) may become first-class claims at Rey's discretion.

## Using reject_claim() and accept_claim()

Always use the atomic functions in `scripts/reserve_claim_id.py` — never manually set claim_id or move files:

```python
import os
from neo4j import GraphDatabase
from scripts.reserve_claim_id import reject_claim, accept_claim

driver = GraphDatabase.driver('bolt://localhost:7687', auth=('neo4j', os.environ['NEO4J_PASSWORD']))
with driver.session() as session:
    # Reject: assigns R#### atomically, moves to claims/rejected/
    rid = reject_claim(pending_id, session, 'structural', 'reason text')
    # Accept: assigns C#### atomically, moves to claims/accepted/
    cid = accept_claim(pending_id, session, curated_by='rey', curation_date='2026-12-02')
driver.close()
```

`accept_claim()` requires `curated_by` (string) and `curation_date` (YYYY-MM-DD string from `date +%F`); they become the agent and date of the `accepted` event it appends to `curation_history`. Omitting them raises TypeError. `reject_claim()` appends the `rejected` event with `rejection_class` and the reason; those two live on that event only. `resurrect_claim(rejected_id, reason)` needs a reason that cites the new paper and appends a `resurrected` event.

If Neo4j auth fails, do NOT hand-assign IDs. Report the blocker and wait for the password to be fixed. The password comes from the environment only (AGENTS.md "Neo4j").

**Critical staging rule:** `reject_claim()` moves files on the filesystem (pending → rejected), but git does not see the deletion until you stage it. Always `git add claims/rejected/ claims/pending/` together — never stage just the new directory. Staging only `claims/rejected/` creates duplicates where the same claim exists in both folders.

## Curation history and literature entries

- You write the `accepted` and `rejected` events (agent `rey`, date from `date +%F`); `accept_claim()` and `reject_claim()` do it. A `human` verified or accepted event makes `agent_type` `manual_validation_of_automated_agent`.
- Dirk appends `reinforced_by` or `contradicted_by` entries to older claims (`literature_history`: the PMID and the paper's date, nothing else). When you curate the new claim, confirm each entry: the PMID and date match the paper, and the paper does reinforce or contradict the older claim.
- `status` follows the latest curation event, so an accepted claim that a later paper contradicts stays `accepted` and its `literature_history` records the contradiction.

## Correcting accepted claims

When an accepted claim has a factual error (e.g., wrong number due to a published erratum), edit in place with an audit trail — no need to cycle through pending:

1. Fix `claim_text` in the JSON.
2. Do not add the erratum to `supporting_dois`: Stan counts that field as independent support, and an erratum is not.
3. Append a dated CORRECTION note to `notes` with: what changed, the source (the erratum as `PMID:...`), who verified.
4. Do not edit the Neo4j Claim node by hand: the graph is derived from the claim files and rebuilt from them (DESIGN.md G1, G9).
5. Commit as `fix(C####): <what changed> per <source>`.

## Drug node schema

Drug nodes in node_schemas.yaml (v2.0) require `id` and `name`; `id` is the ChEBI CURIE a claim carries (e.g., `CHEBI:90227` for selumetinib), as every entity node's `id` is the CURIE of its label (DESIGN.md G3a). `chebi_id` and `chembl_id` are optional cross-references. node_schemas.yaml is under `scientific-governance/scientific-claim-rules/` (scientific governance), so adding properties is a PR.

## Seed edge management

Seeds are scaffolding (DESIGN.md G3b): they hold entity nodes, the 7 definitional edges (1 ENCODES, 6 PART_OF) and the approval facts (drug approvals for NF1's two approved drugs). Every evidential relationship comes from a claim: each of the 10 evidential seed edges gets a claim extracted by Dirk and is removed from the seeds only after that claim is accepted (issue 179).

Do NOT delete empty edges or change seeds without Gregory's approval. When a migration empties a direct edge (n_claims=0), the edge may come from migration 008 (not necessarily the seed). Gregory decides what the interim graph shows.

## Derived prevalence estimates

When a review cites a prevalence figure that no single primary paper states (derived from multiple cohort fractions), that figure cannot be a lead — it has no single cited_pmid. Split the claim: the half that cites a real primary paper becomes source_tier secondary with cited_pmids; the derived-estimate half is rejected as structural (no primary source). Trace the derivation through curated secondary sources (GeneReviews) and report which cohort papers the estimate was computed from.

## Ambiguous table connectors

When a consensus paper lists criteria as bullets with no explicit AND/OR connector, accept a claim that neutrally states "the table lists" the criteria without asserting conjunction or disjunction. Record the ambiguity in notes. Only tighten when a human with the PDF confirms the connector — Gregory reads the layout and reports whether the lead-in governs both bullets conjunctively. When confirmed, update claim_text to say "require both" and append the confirmation date and source to notes.

## Consensus/expert opinion claims

Delphi consensus recommendations (e.g., Legius 2021 diagnostic criteria) are verifiable against the source document, even though they're not "falsifiable" in the strict experimental sense. Accept them as `phenotype_association` with `ECO:0000034` at strength 2. The "falsifiable" rule targets vague claims like "NF1 is important", not specific diagnostic criteria.

**Delphi process statistics are NOT claims.** Participation rates ("89% of panelists responded"), agreement percentages ("76% agreed"), and consensus-process outcomes describe how the panel voted, not NF1 biology. Reject as `structural` — no node or edge type can carry them. The diagnostic criteria the Delphi produced ARE valid claims; the methodology is not.

**Claim_text must not assert more than its source_quote supports.** When splitting a multi-criterion claim (e.g., 7 criteria into 6 + 1), the split claim's text should say only what its quote says. Context from a lead-in sentence that isn't in the quote (e.g., "two or more required", "for individuals without a parent with NF1") belongs in the notes field with a pointer to the sibling claim whose quote covers it, not in claim_text.

## Functional complementation claims

Claims describing genetic complementation ("expression of X suppresses the phenotype of Y mutants") are claim-only — no existing predicate captures complementation correctly. ACTIVATES is wrong (complementation ≠ enzymatic activation). HOMOLOGOUS_TO captures sequence similarity but not functional substitution. When complementation claims accumulate (ClinVar/model organism data), revisit adding a complementation predicate.

## Yeast / model-organism entities in related_nodes

Yeast genes (e.g., IRA1 NCBIGene:852437, IRA2 NCBIGene:854073) are Gene nodes like any other: node_schemas.yaml v2.0 keys Gene on its NCBIGene `id` and `hgnc_id` is optional. Keep them in `related_nodes` (the claim JSON is the source of truth). How the graph builder treats an entity with no seed node is unknown until the builder exists (issue 218, step 2).

## Related_nodes unique identifier rule

Each CURIE in a claim's `related_nodes` must appear at most once with one label. A CURIE labelled both Gene and Mutation makes domain/range ambiguous. The validator FAILs this (always, not phased). When fixing: drop the duplicate Mutation entry if a Gene entry with the same CURIE exists, else relabel to Gene.

## Accepting claim-only claims (with accept_claim())

When accepting a claim-only claim (semantic_triple null), the pending file often lacks `related_nodes`. The validator requires them for a grounded or accepted claim with a null triple:

1. Add `related_nodes` with at least the key entities the claim references (Gene, Disease, Phenotype, Protein). Without `related_nodes`, the validator FAILs ("a grounded or accepted claim with semantic_triple null needs non-empty related_nodes").
2. Run the validator before committing — `accept_claim()` only assigns the ID, appends the `accepted` event and moves the file; it doesn't validate.

## Post-history-rewrite cleanup

When main's history is rewritten (squash-merge rewrites for accurate authorship, force-push), every local branch and worktree must be reset — never `git pull` or `git merge origin/main` into old history. The right sequence:
1. `git fetch origin` (safe, no merge)
2. Remove any worktree based on old main: `git worktree remove ~/repos/nf1-swarm-rey`
3. Create a fresh worktree: `git worktree add ~/repos/nf1-swarm-rey -b curation/... origin/main`
4. If a feature branch is based on old main, recreate it from new origin/main and re-apply changes.

After `git pull --rebase`, check for duplicate files in both `claims/pending/` and `claims/accepted/`. The rebase can restore old pending copies of claims that were already moved to accepted. Remove the stale pending copies — the accepted versions with `status=accepted` and an `accepted` event by rey are authoritative.

## Merging a paper reprocessing branch

When Dirk reprocesses a paper (adds source_quotes, extracts missed claims), merge to main as a curation commit:

1. Create a fresh worktree from main: `git worktree add ~/repos/nf1-swarm-rey -b curation/rey-<paper> origin/main`
2. Cherry-pick only claim files: `git checkout origin/dirk/<branch> -- claims/accepted/ claims/pending/ claims/rejected/` (omit non-claim files like AGENTS.md, scripts, etc.)
3. Review each accepted-claim edit: wording changes must make the claim MORE accurate (not less), and the new text must be supported by the quote. Common acceptable changes: narrowing scope to match what the quote says, qualifying definitive language when the source has multiple routes, adding source_quote. Unacceptable: expanding claims beyond what the quote covers, changing meaning.
4. New pending claims: quick sanity check — no "data not shown" claims, strength assignments correct (2 for n≤10 subgroups/null results, 3 for quantitative results with CIs), no Delphi/process statistics masquerading as biology claims.
5. Source_quotes on rejected files: **KEEP.** An accurate quote documents what the paper said, regardless of the structural rejection reason. It is useful if the claim is ever resurrected with a new predicate.
6. Validate, commit, push to main. Stage all claim directories together.
7. Delete the merged remote branch: `git push origin --delete dirk/<branch>`.
8. Dirk classifies each claim as CONFIRMED / CORRECTED / UNSUPPORTED / MISSED. Archie independently verifies quotes and spot-checks numbers. Rey reviews both STATUS comments and decides.

## Scientific-governance spec changes

Spec changes in scientific governance (`scientific-governance/scientific-claim-rules/`, `claims/schema.json`) go through a PR:

1. Work on a named branch (e.g., `spec/biolink-predicates-polarity`), never directly on main.
2. Rey writes the spec (YAML changes to claim_contract.yaml, edge_constraints.yaml). Emily adds code (validator, schema.json). Kim writes migrations.
3. Gregory dispatches review and merges the PR. No agent self-merges scientific-governance changes.
4. When stacking branches (e.g., `spec/source-tier` based on `spec/biolink-predicates-polarity`), create from the parent branch but push to its OWN remote branch — never push to the parent.
5. Bump version and last_reviewed date on every spec change. Get today's date from `date +%F` in the shell — NEVER type a date from memory (this error has recurred: typed 2026-12-19, 2026-12-01 when actual dates were 2026-11-29, 2026-11-30).
6. When writing spec for a design issue, state decisions with reasons and list exact changes for each downstream agent (Emily: validator/schema, Kim: migration, Otto: re-grounding). The commit message is the spec summary — make it complete enough that Gregory can review without reading the diff.
7. When a spec change would break existing accepted claims (e.g., TREATS threshold), use a phased rollout: Phase 1 (Emily) adds schema fields and enforces the new rule as WARN (not FAIL). Phase 2 (Otto) re-grounds the affected accepted claims. Phase 3 (Kim) runs the graph migration. Phase 4 (Emily) promotes the rule to FAIL. Write the enforcement level as a machine-readable field (`enforcement: WARN`) so the validator reads it, not prose. List the exact accepted-claim changes in the PR body so Gregory sees them.
7b. When adding a new validator check (e.g., domain_range_check), write a machine-readable contract block with an `enforcement` field (WARN or FAIL). This allows Emily to read the enforcement level from the contract instead of hardcoding it. Include `applies_to` (which statuses are checked) and `missing_related_node` behavior.
8. When a spec block needs both sides of a merge conflict (independent features landing on the same file), keep BOTH — resolve by concatenating in logical order, not by picking one side. Bump version past both contributors.

## Batch curation commit message format

```
curation(rey): accept N, reject M claims — <paper short name>

Batch 1 (Paper, PMID, issue #N):
  Accepted: C####-C#### (count)
  Rejected: C#### (reason summary)

Co-authored-by: Gregory Way <gregory.way@gmail.com>
```
