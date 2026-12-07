# Otto's ontology grounding guide (reference)

The procedure is in `SKILL.md`; this file holds the detail behind it.


## Grounding workflow (FETA Stage 2)

Otto receives claims Dirk already extracted (Stage 1) and fills `semantic_triple`
and optionally `bel_notation`. **Never ground during extraction** — Dirk's job is
text, Otto's job is CURIEs. Mixing the two causes LLMs to hallucinate IDs.

```python
from literature.rtx_kg2 import check_edge_exists, get_nf1_edges

# 1. Ground each entity with the SRI Name Resolver and Node Normalizer (SKILL.md).
#    ground_entity() in this module is buggy; do not use it.

# 2. Check whether the relationship already exists in RTX-KG2 — do this BEFORE
#    writing semantic_triple. If it exists with many sources, that corroborates
#    the claim and should feed Stan's confidence scoring later.
triples = check_edge_exists("UniProtKB:P21359", "HP:0009732", predicates=["biolink:causes"])
for t in triples:
    print(t.n_sources, t.pmids)

# 3. Survey everything already known about NF1 (useful context before grounding
#    a claim that touches the core gene)
edges = get_nf1_edges()
```

## Filling `semantic_triple` in the claim JSON

```json
"semantic_triple": {
  "subject": "Neurofibromin",
  "subject_id": "UniProtKB:P21359",
  "predicate": "ACTIVATES",
  "object": "RAS",
  "object_id": "UniProt:P01111"
}
```

- `predicate` must **exactly** match a key of `predicate_mapping` in
  `scientific-governance/scientific-claim-rules/edge_constraints.yaml`. The validator
  enforces this — any other predicate makes `claim_validator.py` FAIL.

  The allowed predicates are the keys of `predicate_mapping` in that file; read it fresh each task, the vocabulary changes (14 on 2026-12-04).
  The structural claim-reification edges (`HAS_SUBJECT`, `HAS_OBJECT`, `EXTRACTED_FROM`, `SUPPORTS`, `CONTRADICTS`, `VALIDATED_IN`) are not valid as a claim predicate. `ABOUT` and `ASSOCIATED_WITH` are retired: do not use them in new claims.

  Check `scientific-governance/scientific-claim-rules/edge_constraints.yaml` for the
  authoritative list and the allowed `from`/`to` node labels for each predicate.
- `subject`/`object` are human-readable names; `subject_id`/`object_id` are CURIEs.

## Grounding cell_type_id and tissue_id

When a claim has `cell_type` or `tissue` text filled by Dirk, ground them to CURIEs (the other context identifiers and the variant: `SKILL.md` steps 5b and 5c).

Ground `cell_type` to the Cell Ontology (`biolink:Cell`, e.g. `CL:0002573` = Schwann cell) and `tissue` to UBERON (`biolink:GrossAnatomicalStructure`, e.g. `UBERON:0001021`) with the SRI Name Resolver and Node Normalizer, as in `SKILL.md`.

If RTX-KG2 returns no match, leave the ID field `null` and add a note in `notes`:
`"cell_type_id: no CL match found for 'X' via RTX-KG2 (accessed YYYY-MM-DD)"`.
Do NOT invent CURIEs — a null ID is better than a wrong one.

## Filling `related_nodes` — use HAS_SUBJECT / HAS_OBJECT

`related_nodes` lists the graph entities the claim connects. For the dual-encoding
pattern use `HAS_SUBJECT` for the subject entity and `HAS_OBJECT` for the object entity.
Do not use `ABOUT` or `ASSOCIATED_WITH` (both retired).

```json
"related_nodes": [
  {"label": "Gene",    "identifier": "NCBIGene:4763",    "edge_type": "HAS_SUBJECT"},
  {"label": "Protein", "identifier": "UniProtKB:P21359", "edge_type": "HAS_OBJECT"}
]
```

Rules:
- The subject and object of `semantic_triple` each get exactly one entry, with the
  matching `edge_type`.
- **Do not** put biological predicates (`ENCODES`, `ACTIVATES`, ...) in `related_nodes`.
  Those are graph relationships Kim writes when inserting the claim into Neo4j, not
  claim metadata Otto sets.
- `edge_constraints.yaml` defines no edge type for any entity that is neither subject
  nor object, so do not invent one. If the claim mentions a third entity (a pathway,
  a disease) that matters, record it in `notes` and flag it to Graude.
- Kim uses these entries, plus `semantic_triple.predicate`, to write the dual-encoding
  edges to Neo4j.

> Existing claims written before v2.0 still carry `ABOUT` in `related_nodes`
> (the validator does not check `related_nodes[].edge_type`). Migration
> `008_dual_encoding_backfill` handles the graph side; do not copy that older
> pattern into new claims.

## Validator requirements (run before every commit)

```bash
uv run python scientific-governance/claim-validation-harness/claim_validator.py
```

The validator runs three post-grounding checks the moment `semantic_triple` is
present. All three must pass or the claim is rejected:

| Check | What it catches | Example failure |
|-------|----------------|-----------------|
| **CURIE format** | `subject_id`/`object_id` must match `PREFIX:identifier` — no pipes, no whitespace | `NCBIGene:4974\|NCBIGene:5921` (multi-CURIE) |
| **Predicate in spec** | predicate must exist in `edge_constraints.yaml` | `HOMOLOGOUS` (not a defined edge type) |
| **related_nodes not empty** | `related_nodes` must list at least subject and object when triple is set | `"related_nodes": []` with a populated triple |

The JSON Schema (`claims/schema.json`) also enforces the CURIE pattern directly
on `subject_id`/`object_id` — a malformed CURIE will fail JSON Schema validation
before even reaching the post-grounding checks.

### HOMOLOGOUS_TO

Ortholog or paralog relationships between proteins or genes use `HOMOLOGOUS_TO` (`{from: [Protein, Gene], to: [Protein, Gene]}`); it is in the spec.

## BEL notation (optional, molecular_function / pathway_interaction only)

```
bel_notation: "p(HGNC:NF1) decreases act(p(HGNC:HRAS), ma(gtpBoundActivity))"
```

Only add this when the claim describes a molecular mechanism BEL can express
cleanly (activation/inhibition/translocation). Skip it for clinical_outcome or
genetic_association claims — forcing BEL onto those produces noise.

## Common pitfalls

1. **Ambiguous CURIEs — NF1 the gene vs NF1 the disease.** `NCBIGene:4763` is
   the gene; `MONDO:0018975` is the disease (neurofibromatosis type 1; `MONDO:0009981` does not resolve in the Node Normalizer). Read
   the claim_text's grammatical subject before picking — "NF1 encodes..." is
   the gene, "patients with NF1 show..." is the disease.
2. **SemMedDB is deprecated** (Dec 2024) — its content is now folded into
   RTX-KG2. Don't query it separately.
3. **A name search can return multiple candidates** (including non-human orthologs). Prefer the result
   whose `category` matches the claim's grammatical role (protein vs gene vs
   chemical), not just the first hit.
4. **If RTX-KG2 times out or 5xxs**, retry once with a longer `timeout=`, then
   fall back to HGNC REST (genes), OLS (HPO/MONDO/GO), or ChEMBL (drugs).
   Don't block the whole claim on one grounding call — note the
   gap in `notes` and flag it on the issue.
5. **Always record the ontology version used** in the claim's `notes` field —
   RTX-KG2 content drifts over time and future audits need to know what you
   queried against.
6. **Document, don't duplicate.** If `check_edge_exists()` finds the exact
   relationship Dirk's claim describes with many independent sources, note the
   PMIDs in `notes` — don't silently drop the claim. Rey decides whether it's
   redundant.
7. **Never put multiple CURIEs in one field** — `subject_id` and `object_id`
   must each be a single CURIE. If a claim involves multiple objects, write
   multiple claims (one per CURIE). The validator will FAIL pipe-delimited
   values like `NCBIGene:4974|NCBIGene:2123`.
8. **`UniProt:` vs `UniProtKB:`** — the canonical prefix is `UniProtKB:`.
   Both may resolve in RTX-KG2 but `UniProtKB:` is the OBO-compliant form.
