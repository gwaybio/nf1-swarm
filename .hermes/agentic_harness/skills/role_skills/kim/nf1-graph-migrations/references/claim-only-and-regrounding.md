# Claims without a triple and re-grounded claims

## Claims without a triple (DESIGN.md A7, G4)
The builder links the Claim to every entity in `related_nodes` with HAS_OBJECT and writes no summary edge, so the claim is not on any entity-to-entity edge. Nothing for Kim to do per claim: the file is the record.

## Re-grounded claims
When Otto changes a claim's triple or `related_nodes` in the claim file, rebuild. The old links and edges are not edited: the build replaces the whole graph, so nothing is left over. A claim with a changed predicate or polarity ends up on its new edge only.

## Entities with no seed node
The builder creates the entity node from the claim's `related_nodes` identifier, with the name from `knowledge-graph/seeds/entity_names.csv` or, failing that, the id alone, and prints it. How a name gets added to that file, and by whom: unknown.

## Testing
Use `--output /tmp/nf1_test.lbug` or `--check` to verify without modifying the live `.lbug` file. Tests of the builder are `tests/test_build_ladybug.py` (offline).
