---
name: nf1-ground-claims
description: Use when grounding NF1 claim entities to CURIEs (Otto).
version: 1.1.0
metadata:
  hermes:
    tags: [NF1, ontology, RTX-KG2, grounding]
---

# Ground claims (Otto)

Your role skill. Load before grounding claims. Extraction is Dirk's job; judging biology is Rey's. Skip `source_tier: secondary` claims.

## Stage 2 — Ground

1. **Resolve CURIEs via SRI Name Resolver + Node Normalizer:**
   ```python
   import requests
   cands = requests.post("https://name-resolution-sri.renci.org/lookup",
       params={"string": "selumetinib", "offset": 0, "limit": 5, "biolink_type": "biolink:SmallMolecule"}, timeout=30).json()
   norm = requests.post("https://nodenormalization-sri.renci.org/get_normalized_nodes",
       json={"curies": ["CHEBI:90227"]}, timeout=30).json()
   ```
   Always filter Name Resolver by taxon (`NCBITaxon:9606` for human) — non-human orthologs often rank first. Disambiguate using `claim_text` (e.g., NF1 gene = `NCBIGene:4763`; NF1 disease = `MONDO:0018975`, not `MONDO:0009981`). Document grounding source/versions and date in `notes` (or in your STATUS comment if asked not to edit `notes`).
2. **Check RTX-KG2 for existing edges** (`from literature.rtx_kg2 import check_edge_exists`). Record resource counts and PMIDs in `notes` as leads only, never as independent support. Note known failures; an empty response can also mean a failed lookup.
3. **Fill `semantic_triple`:** Read `scientific-governance/scientific-claim-rules/edge_constraints.yaml` on `main` (`predicate_mapping` is authoritative) and match both evidence level and domain/range:
   - Drug → Disease: `TREATS` (clinical) or `BENEFICIAL_IN_MODELS_OF` (preclinical). Individual AE with incidence: `HAS_ADVERSE_EVENT`.
   - Gene/Mutation → Disease/Phenotype: `GENE_ASSOCIATED_WITH_CONDITION` (never Gene `CAUSES` Disease — `CAUSES` requires Mutation; `ACTIVATES`/`INHIBITS` require Protein, not Gene). Disease → Phenotype: `HAS_PHENOTYPE`. Flip Disease → Gene to Gene → Disease.
   - **Claim-only (`semantic_triple: null`, DESIGN.md A7):** Use for measured clinical outcomes (PFS, pain, QoL, motor function), summary safety/dose profiles, null statistical findings ("no correlation"), natural-history observations, generic drug classes ("a MEK inhibitor"), or mutant-specific protein negations where only gene-level CURIEs exist. List all named entities in non-empty `related_nodes`.
   - **Negative directional results:** Keep the same predicate and set `result_polarity: "negative"` (never flip `ACTIVATES` to `INHIBITS`) only when the object has the right granularity.
   - Re-verify any pre-populated Stage 1 triples; flag unsplit multi-object/multi-context claims for Dirk.
4. **Fill `related_nodes`:** Triple subject gets `"edge_type": "HAS_SUBJECT"`, all other entries `"HAS_OBJECT"`; claim-only claims use `"HAS_OBJECT"` for all entries. Every triple endpoint CURIE must appear in `related_nodes` with a single label matching the predicate's `from`/`to` (never duplicate a CURIE across labels, e.g. Gene + Mutation).
5. **Ground context IDs (DESIGN.md A5):** Populate `organism_id` (NCBITaxon), `cell_line_id` (Cellosaurus `CVCL_...`), `cell_type_id` (CL), `tissue_id` (UBERON), `genotype_id` (MGI allele; keep zygosity/Cre in text), and optional `assay_id` (OBI). Verify with `uv run python scripts/identifier_lookups.py --claim <file>`. Leave null rather than guess (e.g., tumor identity belongs in MONDO, not CL/UBERON; primary cultures/xenografts lack Cellosaurus IDs).
6. **Normalize variants:** Run `uv run python scripts/variant_normalizer.py --claim <file>` and copy `NC_000017.11` + MANE Select (`NM_001042492.3`, `NP_001035957.1`), tool, version, and date into `variant`. Never alter Dirk's `text` or `reference_sequence` or guess a missing reference sequence (MANE differs from `NM_000267` after `c.4110`).
7. **Check `evidence_type`, optional `bel_notation`, and rubric:** Confirm the ECO ID and label against `claim_contract.yaml`. Fix mechanical rubric/structural defects yourself (abstract-only cap ≤ 3; strength 5 requires independent replication) instead of bouncing back.
8. **Record `grounded` event, validate, commit, push, report:**
   - Append `{"event": "grounded", "date": "<date +%F>", "agent": "otto"}` to `curation_history` (when re-grounding a rejected claim, keep the `rejected` event and reset `status: "pending"`).
   - Edit only assigned claim IDs. For accepted claims with hand-formatted arrays, use targeted text edits rather than `json.dumps` reflow, and check `git diff`.
   - Run `claim_validator.py` and `scripts/check_claim_folders.py` (0 failures), commit in your worktree, push with explicit refspec, post `[Otto] STATUS:` on the issue (zero `@` handles) listing per-claim triples/null reasons + commit SHA + validator output, and notify Graude.

## Source fidelity

Check required Phenotype and Disease labels by claim type. Never substitute a drug class for a compound or choose among ambiguous forms by name alone. Flag unresolved identity. Preserve analytical method text even without an OBI mapping. For a reported registration check that the result actually uses that study, not another trial in discussion. Use `ClinicalTrial` and `CLINICALTRIALS:NCT…` in `related_nodes` only when the registration is supported; keep unresolved roles explicit in notes. Do not infer cohort identity from an ID. If matching evidence yields nothing, inspect all same-publication siblings, including quotes and claim-only records; distinguish incomplete lookup from absence.

## Pitfalls

- **Proposing new Biolink predicates:** Verify with `from bmt import Toolkit; t = Toolkit(); t.get_element(name)` and check permissible qualifier values before recommending a spec PR (spec files are PR-only).
- **Do mechanical fixes yourself** instead of round-tripping structural fixes through Graude.

## On-demand references
Load only when needed: `references/curie-registry.md` (verified common NF1 CURIEs), `references/guide.md` (extended grounding guide), `.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md` (domain/range & polarity patterns).
