# Gap Discovery Cypher Queries

These queries require the dual-encoding schema (typed direct edges + reified Claim nodes with HAS_SUBJECT/HAS_OBJECT). They are not possible with generic ABOUT edges.

## Pattern 1: Druggable gaps

NF1 mechanistic neighbors (proteins, pathways within 2 hops) that have no drug targeting a disease they are associated with.

```cypher
MATCH (g:Gene {curie:"NCBIGene:4763"})
      -[:ACTIVATES|INHIBITS|PART_OF*1..2]-(target)
WHERE target:Protein OR target:Pathway
AND NOT EXISTS {
  MATCH (d:Drug)-[:TREATS]->(dis:Disease)<-[:ASSOCIATED_WITH]-(target)
}
RETURN target.curie, target.name, labels(target)
```

Use case: therapeutic hypothesis generation. Finds candidates for drug repurposing or novel target identification.

## Pattern 2: Fragile evidence

High-strength claims backed by only one source — most vulnerable to publication bias or non-replication.

```cypher
MATCH (s)-[r:TREATS|ASSOCIATED_WITH|CAUSES]->(o)
WHERE size(r.claim_ids) = 1
WITH s, r, o
MATCH (c:Claim {claim_id: r.claim_ids[0]})
RETURN s.curie, type(r) AS predicate, o.curie,
       c.source_pmid, c.evidence_strength
ORDER BY c.evidence_strength DESC
```

Use case: prioritizes Dirk's literature search for corroborating or contradicting evidence. Highest-value targets for Stan's bias assessment.

## Pattern 3: Disputed territory

Entity pairs where contradictory claims exist — the scientific frontier.

```cypher
MATCH (c1:Claim)-[:CONTRADICTS]-(c2:Claim)
WITH c1, c2
MATCH (c1)-[:HAS_SUBJECT]->(s)<-[:HAS_SUBJECT]-(c2),
      (c1)-[:HAS_OBJECT]->(o)<-[:HAS_OBJECT]-(c2)
RETURN s.curie, s.name,
       c1.semantic_triple.predicate AS pred1,
       c2.semantic_triple.predicate AS pred2,
       o.curie, o.name,
       c1.evidence_strength AS str1,
       c2.evidence_strength AS str2,
       c1.source_pmid AS pmid1,
       c2.source_pmid AS pmid2
```

Use case: maps where the NF1 literature disagrees. These triples deserve the most rigorous bias assessment. Combined with Archie's CONTRADICTS edges, this produces a disagreement map.
