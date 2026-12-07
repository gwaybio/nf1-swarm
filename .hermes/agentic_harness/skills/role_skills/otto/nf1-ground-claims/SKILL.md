---
name: nf1-ground-claims
description: Use when grounding NF1 claim entities to CURIEs (Otto).
version: 1.0.0
metadata:
  hermes:
    tags: [NF1, ontology, RTX-KG2, grounding]
---

# Ground claims (Otto)

Your role skill. Load it before grounding claims. Extraction is Dirk's job; judging the biology is Rey's.

## Method

For entity grounding (Stage 2), we use **RTX-KG2** (Chamberlain et al., 2023)
as the primary oracle — 73+ biomedical knowledge sources in a single
Biolink-compliant TRAPI graph at `https://kg2cploverdb.transltr.io/query`.
This supersedes direct SemMedDB queries; SemMedDB (Kilicoglu & Shin, 2012)
was deprecated by NLM in December 2024 and is now incorporated into RTX-KG2.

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
   - Drug -> Disease: `TREATS`; `BENEFICIAL_IN_MODELS_OF` for preclinical models. When a drug is FDA-approved, the TREATS edge is backed by a seed fact (Gregory's decision: rare approvals go in seeds, not claims).
   - Drug -> Phenotype/Disease (safety): `HAS_ADVERSE_EVENT` for individual adverse-event claims with reported incidence. Summary toxicity profiles ("most common AEs were...") and tolerability findings (dose reductions, discontinuations) are claim-only — no direct edge.
   - Gene/Mutation -> Disease/Phenotype: `GENE_ASSOCIATED_WITH_CONDITION`; Disease -> Phenotype: `HAS_PHENOTYPE`. If the claim text runs Disease -> Gene, flip subject and object. `ASSOCIATED_WITH` is retired; never use it.
   - Check the claimed relation is the one the evidence supports: a gene-disease triple is wrong for a claim about a drug class, and a TARGETS triple needs a Drug subject. A generic class ("a MEK inhibitor") has no single CURIE: leave the triple null and say why rather than substituting the target gene.
   - **Domain/range matters:** subject and object node types must match the predicate's `from`/`to` in edge_constraints.yaml. Gene CAUSES Disease = wrong (needs Mutation); change to GENE_ASSOCIATED_WITH_CONDITION. Gene ACTIVATES Protein = wrong (needs Protein subject too); change the CURIE to UniProt protein. See `.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md` for decision patterns.
   - If the claim reports a measured clinical outcome (PFS, pain, QoL, motor function), a summary safety/dose event, a null statistical finding, or a natural-history observation, it is **claim-only**: set `semantic_triple` to null and list every entity it names in `related_nodes` (non-empty; DESIGN.md A7). Do NOT force it onto TREATS or any other drug-disease predicate.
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
   For **negative / null-result claims** ("does NOT stimulate X", "no change in Y"): never use a contradicting predicate (INHIBITS for "does not activate"). Use the SAME predicate with `result_polarity: negative` in the semantic_triple — but ONLY when the object is at the correct granularity. If the negative result is about a mutant protein and only gene-level CURIEs exist, leave `semantic_triple` null (claim-only) to avoid false contradictions with positive wild-type claims on the same gene pair. SPRINT-type null findings ("no correlation", "no change in visual acuity") are NOT result_polarity=negative — they are claim-only because they don't test a directional hypothesis about the primary relationship. See `.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md` for the full taxonomy.

5. **Fill `related_nodes`** — exactly one entry for the triple's subject (`"edge_type": "HAS_SUBJECT"`) and one for its object (`"HAS_OBJECT"`), with the node label (Drug, Disease, Gene, ...). `ABOUT` is retired. Never put biological predicates in related_nodes; a third entity goes in `notes` or the report, not in an invented edge type. See `references/guide.md`.

5b. **Ground the context identifiers** Dirk left empty (DESIGN.md A5): `organism_id` (NCBI Taxonomy: `NCBITaxon:9606` human, `10090` mouse, `4932` yeast species or `559292` strain S288C; both are accepted), `cell_line_id` (Cellosaurus `CVCL_...`), `cell_type_id` (Cell Ontology), `tissue_id` (UBERON), `genotype_id` (MGI allele accession; zygosity and the Cre driver stay in the text) and, optionally, `assay_id` (OBI). Construct has no identifier. Resolve and check each one with `uv run python scripts/identifier_lookups.py --claim <file>`: it returns the label the source gives, which you compare with the paper's words (exit 0 all resolve, 1 one does not, 2 could not run). Cell Ontology has no neurofibroma or MPNST cell types and UBERON no peripheral nerve or tumor terms: tumor identity belongs to MONDO; xenografts and primary cultures have no Cellosaurus entry (use cell type, tissue and the text). Leave an identifier null rather than guess it.

5c. **Normalize the variant** with `uv run python scripts/variant_normalizer.py --claim <file>`. It prints the `variant` object (the file is never written): copy the genomic HGVS on `NC_000017.11`, the MANE Select forms (`NM_001042492.3`, `NP_001035957.1`), the tool, its version and the date into the claim. Never change Dirk's `text` or `reference_sequence`, and never fill in a missing reference sequence: a bare `c.` number is ambiguous (MANE differs from `NM_000267` after `c.4110`), so the tool refuses a variant without one; leave the normalized parts empty and say why in the report. Rey spot-checks 3 to 5 normalizations when the first variant-bearing claims arrive.

5d. **Check the ECO term** in `evidence_type` against `claim_contract.yaml` `evidence_types` (exact id and label; `identifier_lookups.py` checks the label too). `ECO:0000178` is living cells including yeast and `ECO:0000181` is cell-free, as Dirk read them in the methods; `ECO:0000033` goes on a secondary claim and only there.

6. **Optional `bel_notation`** for molecular/pathway claims:
   `a(CHEBI:selumetinib) -| path(MONDO:"plexiform neurofibroma")`

7. **Fix rubric conflicts during grounding** when you spot them (the rubric is guidance and reports a WARN): abstract-only claims are capped at 3, and strength 5 needs independent replication, not an evidence type. Change `evidence_type` to the ECO term the methods support rather than inflating strength.

8. **When re-grounding rejected claims:** leave the `rejected` event in `curation_history`, append a `grounded` event, and reset `status` to `"pending"`.

9. **Record the grounding, then validate, commit, push, report:** append `{"event": "grounded", "date": <date +%F>, "agent": "otto"}` to `curation_history` (it may appear more than once). A null triple is by design only after a `grounded` event. Run `uv run python scientific-governance/claim-validation-harness/claim_validator.py` and `uv run python scripts/check_claim_folders.py` (all must PASS), commit in your own worktree as AGENTS.md says, push with an explicit refspec, then post a factual STATUS comment on the GitHub issue listing per claim the grounded triple or the reason it was not grounded, plus the commit SHA, validator result and whether it is ready for Rey. Then send a brief `message_agent` to Graude. Only touch the claim IDs you were assigned; leave held/review-sourced claims byte-identical.
   - When a task says not to edit `notes`, record the ontology/service version (Node Normalizer Babel release, bmt Biolink version, access date) in the STATUS comment instead.
   - Edit claim JSON so that only the intended fields move, and check `git diff` shows nothing else changed. For pending claims a read-modify-write with `json.dumps(indent=2)` is fine. For ACCEPTED claims (hand-formatted arrays such as `supporting_dois`) `json.dumps` reflows unrelated lines: edit by exact-string replace or regex on the raw text, assert each pattern matches exactly once, and `json.loads` the result before writing.
   - When you change the triple, make `related_nodes` agree: every triple endpoint CURIE must appear in `related_nodes` with exactly one label, and that label must be in the predicate's `from`/`to` list (this is how the domain/range validator reads node types). A `Mutation` label on a gene CURIE is wrong: drop it when a `Gene` entry for the same CURIE exists, otherwise relabel it Gene. See `.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md` (domain/range).

## Quick reference

```python
# ground with the SRI APIs directly; ground_entity() is buggy
import requests
NAME_RESOLVER = 'https://name-resolution-sri.renci.org/lookup'
NODE_NORMALIZER = 'https://nodenormalization-sri.renci.org/get_normalized_nodes'
from literature.rtx_kg2 import check_edge_exists  # edge lookup works fine
```
```bash
uv run python scientific-governance/claim-validation-harness/claim_validator.py
uv run python scripts/check_claim_folders.py
```

Common CURIEs: `references/curie-registry.md`. Fuller guide (triples, `related_nodes`, validator checks, BEL, pitfalls): `references/guide.md`.

## Pitfalls

- **Never ground entities in Stage 1.** Core FETA principle — LLMs hallucinate ontology IDs when asked to extract and ground simultaneously.
- **SemMedDB is deprecated** (Dec 2024). Use RTX-KG2 — SemMedDB content is now incorporated into RTX-KG2.
- **Ambiguous CURIEs:** NF1 gene = `NCBIGene:4763`; NF1 disease = `MONDO:0018975` (not MONDO:0009981, which is an obsolete/narrower OMIM-mapped term). Always use `claim_text` context to disambiguate before accepting a CURIE.
- **Do mechanical fixes yourself** — when a claim was rejected for a structural reason you can fix (wrong predicate, missing field, rubric conflict), just fix it. Do not delegate back to the agent who extracted it or propose a roundtrip through Graude. If the edge type or schema needed for the fix now exists, apply it.
- **`ground_entity()` in `literature/rtx_kg2.py` is buggy** — the ARAX `/entity` endpoint returns a dict keyed by query term, but the function iterates it as a list and fails with `'str' object has no attribute 'get'`. Use the SRI Name Resolver + Node Normalizer directly (see Stage 2 procedure above) until the module is fixed.
- **Canonical CURIEs for common NF1 entities** (verified via SRI Node Normalizer): selumetinib=CHEBI:90227, mirdametinib=CHEBI:88249, trametinib=CHEBI:75998, binimetinib=CHEBI:145371, plexiform neurofibroma=MONDO:0003304, optic pathway glioma=MONDO:0016167, low-grade glioma=MONDO:0021637, MPNST=MONDO:0017827, Legius syndrome=MONDO:0012669, SPRED1=NCBIGene:161742, neurofibromin=UniProtKB:P21359, RASA1=NCBIGene:5921, HRAS=NCBIGene:3265, KRAS=NCBIGene:3845, MAP2K1=NCBIGene:5604. Full table in `references/curie-registry.md`.
- **Validate Biolink predicate names with bmt before proposing them** — common biology terms (encodes, inhibits, activates, targets) are NOT Biolink predicates. The actual Biolink equivalents differ (has_gene_product, affects+qualifiers, physically_interacts_with). Check every mapping with `from bmt import Toolkit; t = Toolkit(); t.get_element(name)` before writing it into edge_constraints.yaml (`t.get_model_version()` gives the pinned version; the package is `bmt`, not `biolink_model_toolkit`). Qualifier slot names existing is not enough: read the allowed values with `t.get_element(t.get_element(slot).range).permissible_values`. Qualifiers cannot live in `semantic_triple` (closed schema); recommend they sit in the edge_constraints mapping and be written onto graph edges at write time. Spec files are scientific governance: recommend, and change them only by PR.
- **predicate_mapping in edge_constraints.yaml is the authoritative predicate list.** The `allowed_predicates` block in claim_contract.yaml was removed in v2.5 — it was a duplicate that drifted. The validator reads `predicate_mapping` only. If a test pins the two lists as equal, it needs updating after the removal.
