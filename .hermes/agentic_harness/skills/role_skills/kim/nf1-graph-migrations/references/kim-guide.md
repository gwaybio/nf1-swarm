# Kim's graph guide (reference)

The procedure is in `SKILL.md`. The builder's docstring (`scripts/build_ladybug.py`) is the authority on what it writes; this file only adds what an operator needs around it.

## What the graph holds
- Entity nodes keyed on the CURIE `id` (`node_schemas.yaml` v2.0), Publication nodes keyed on the bare PMID and DOI, Claim nodes with the properties `node_schemas.yaml` lists for Claim, and Counter nodes (kept by the builder, raised to the highest claim and rejection id in the claim folders).
- One summary edge per (subject, predicate, object, result_polarity) between entities, with `claim_ids` and `first_reported`. The predicate is the edge type; evidence, context and `knowledge_level` stay on the claim.
- A HAS_SUBJECT or HAS_OBJECT link from each Claim to every entity in its `related_nodes`, and EXTRACTED_FROM to its Publication.
- Nothing else: no ABOUT edge, no flattened triple on the Claim, no rejected claim.

## Polarity
A traversal that does not filter on `r.result_polarity` counts negative evidence as support. Use `WHERE r.result_polarity = 'positive'` unless you want both.

## Query patterns
```cypher
// Accepted claims by evidence strength (saved: knowledge-graph/queries/claims_by_evidence.cypher)
MATCH (c:Claim {status: 'accepted'}) RETURN c.claim_id, c.claim_text, c.evidence_strength ORDER BY c.evidence_strength DESC;
// Does a claim exist? Look it up by id, not by text
MATCH (c:Claim {claim_id: $claim_id}) RETURN c;
// Downstream of NF1 (see pathway_traversal.cypher)
MATCH path = (:Gene {id: 'NCBIGene:4763'})-[:ENCODES]->(:Protein)-[:INHIBITS|ACTIVATES*1..3]->(downstream) RETURN path LIMIT 25;
```
Save new reusable queries under `knowledge-graph/queries/` as `.cypher` files.

## Claim IDs
Never hand-assign a `claim_id`: `scripts/reserve_claim_id.py` (`next_claim_id`, atomic via local `fcntl.flock` under `<git-common-dir>`) assigns IDs without touching the graph; the builder also records Counter nodes floored to the highest claim and rejection IDs.

## Pitfalls
1. A node or edge that violates `node_schemas.yaml` or `edge_constraints.yaml` breaks what `approval_checker.py` checks; those files are the contract, not the builder.
2. No ad-hoc node or edge types: a claim that needs one is a schema change (issue and Rey's approval first).
3. A local graph change that exists only in an uncommitted `.lbug` file is invisible to CI and to anyone who re-clones: change the seeds or the claim files, commit, and rebuild.
4. No semicolon inside a string or comment in a seed file (the builder splits seed statements on semicolons).
