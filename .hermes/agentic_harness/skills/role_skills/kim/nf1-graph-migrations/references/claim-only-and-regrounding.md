# Claim-only claims and re-grounding migrations

## Claim-only writer path (semantic_triple is null)
- The writer takes this path when semantic_triple is null: read `related_nodes`, never the triple. Write Claim node, EXTRACTED_FROM, one HAS_OBJECT per related node. No HAS_SUBJECT, no direct edge, result_polarity default positive.
- related_nodes has a CURIE but no name, and nodes are keyed on name/symbol. Resolve each node by the CURIE property it stores (Gene ncbi_gene_id bare, Protein uniprot_id bare, Disease mondo_id, Phenotype hpo_id, Drug chebi_id). If the node is missing, STOP with a clear error; never create a nameless node. Drug has no CURIE property in node_schemas (chembl_id only), so a migration must stamp chebi_id first.
- Clear leftovers when a claim changes representation: delete HAS_SUBJECT, delete HAS_OBJECT to nodes no longer listed, null the flattened triple properties, remove the claim from every old direct edge.
- The direct-edge writer path creates BARE nodes (key only, no CURIE) when none exists; the claim-only path cannot find those. Say so when asked why seeds are needed.

## Testing guide code for real
Extract the python block from references/kim-guide.md and exec it per claim against a rolled-back transaction (patch `Session.begin_transaction` to return a shared tx whose `__exit__` does nothing). Compare the resulting state with the migration's. This found: duplicate keyword when claim JSON carries a key the writer also passes (merge into one dict, writer wins), missing optional params (source_doi), and the writer leaving a claim on its OLD edge after a predicate change (only polarity was handled).

## Targeted regeneration
`generate_graph_backfill.py --only IDS --claims-dir DIR --title ... --out FILE [--check]`. Test against claim JSON copies in a scratch dir when the real files have not changed yet or belong to an unmerged branch (`git show origin/<branch>:claims/accepted/X.json`). A migration generated from an unmerged branch only passes --check after that branch merges: say so.

## Missing nodes during re-grounding
Check every needed node (label + CURIE property) read-only first. Create only what is explicitly listed and report it (key = schema unique_on, CURIE alongside); everything else is a MATCH, so a missing node means the link is skipped and picked up on replay. Do not trust the task's premise that a claim has an edge: query where the claim_id actually sits (illegal-triple claims have none).

## Emptied edges
Policy used: keep an edge left with n_claims 0 (may be a seed edge that bootstrap recreates, so deleting is undone). Preferred long term: delete only writer-created edges, needing an origin marker on seed edges (Emily).
