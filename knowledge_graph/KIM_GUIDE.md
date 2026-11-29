# Kim's Graph-Building Guide

> **Python environment:** Always use `uv run python` (or activate `.venv` first).
> Never use bare `python3`, never `pip install`, never create a private venv.
> If an import fails, the interpreter is wrong — not the package. Fix: `cd ~/repos/nf1-swarm && uv run python <script>`.

## Writing an accepted claim to Neo4j

Only write claims that are in `claims/accepted/` (Rey moved them there).
Never write from `claims/pending/`.

```python
import json
import os
from pathlib import Path
import yaml
from neo4j import GraphDatabase

claim = json.loads(Path("claims/accepted/C0042.json").read_text())
driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", os.environ["NEO4J_PASSWORD"]))

# 0. Validate BEFORE any graph write, so a rejected claim leaves nothing half-written.
spec = yaml.safe_load(open("scientific-governance/scientific-claim-rules/edge_constraints.yaml"))
triple = claim["semantic_triple"]            # subject/subject_id, predicate, object/object_id, result_polarity
predicate = triple["predicate"]
# result_polarity lives INSIDE semantic_triple, not at the top level of the claim JSON.
# Absent means positive, so claims written before v2.1 are unchanged.
polarity = triple.get("result_polarity", "positive")
if polarity not in ("positive", "negative"):
    raise ValueError(f"{claim['claim_id']}: unknown result_polarity {polarity!r}")

# A predicate_mapping entry is EITHER a string ("biolink:treats") OR an object
# (ACTIVATES / INHIBITS: biolink_predicate + qualifiers). Normalise it once; never store the
# raw entry, or an object-form mapping ends up as a dict where a Biolink CURIE belongs.
QUALIFIERS = ("qualified_predicate", "object_aspect_qualifier", "object_direction_qualifier")
entry = spec["predicate_mapping"].get(predicate)
if isinstance(entry, str):
    biolink, qualifiers = entry, {k: None for k in QUALIFIERS}
elif isinstance(entry, dict):
    biolink = entry["biolink_predicate"]
    qualifiers = {k: entry.get(k) for k in QUALIFIERS}   # absent -> None, so a stale value is cleared
elif spec.get("retired_edges", {}).get(predicate, {}).get("transitional"):
    biolink, qualifiers = None, {k: None for k in QUALIFIERS}   # e.g. ASSOCIATED_WITH: still valid (validator WARNs), has no Biolink mapping
else:                       # Cypher cannot parameterise a relationship type, so allowlist it
    raise ValueError(f"{predicate} is not a v2.0 predicate - send back to Otto")

with driver.session() as session:
    # ONE transaction for every write below: the Claim node, the old-polarity removal and the new
    # edge commit together or not at all (an exception leaves the graph untouched). Each write is
    # consume()d so a failure surfaces here instead of being dropped.
    with session.begin_transaction() as tx:
        # 1. Create the Claim node itself
        tx.run("""
            MERGE (c:Claim {claim_id: $claim_id})
            SET c.claim_text = $claim_text,
                c.evidence_strength = $evidence_strength,
                c.claim_type = $claim_type,
                c.evidence_type = $evidence_type,
                c.status = $status,
                c.curated_by = $curated_by,
                c.result_polarity = $polarity
        """, polarity=polarity, **claim).consume()

        # 2. Link it to its source publication (EXTRACTED_FROM)
        tx.run("""
            MATCH (c:Claim {claim_id: $claim_id})
            MERGE (p:Publication {pmid: $source_pmid})
            ON CREATE SET p.doi = $source_doi, p.year = $source_year
            MERGE (c)-[:EXTRACTED_FROM]->(p)
        """, **claim).consume()

        # 3. Dual encoding (edge_constraints.yaml v2.0). Write BOTH layers from the claim's
        #    semantic_triple. related_nodes only tells you each entity's label; its edge_type
        #    is NOT a graph edge to write (ABOUT is retired, ASSOCIATED_WITH is transitional).
        node_schemas = yaml.safe_load(open("scientific-governance/scientific-claim-rules/node_schemas.yaml"))["node_schemas"]

        def resolve_node(end):                       # end = "subject" or "object"
            curie = triple[f"{end}_id"]
            label = next(n["label"] for n in claim["related_nodes"] if n["identifier"] == curie)
            # unique_on is NOT the CURIE: Gene -> symbol, Disease/Protein/Drug -> name,
            # Phenotype -> hpo_id. Never invent a property.
            key = node_schemas[label]["unique_on"][0]
            value = curie if key in ("hpo_id", "nct_id") else triple[end]
            # Reuse the existing node's stored value: names are curated ('Selumetinib'), the
            # claim text is not ('selumetinib'), and a casing difference would create a duplicate.
            row = tx.run(
                f"MATCH (n:{label}) WHERE toLower(n.{key}) = toLower($v) RETURN n.{key} AS v LIMIT 1",
                v=value).single()
            if row:
                value = row["v"]
            else:  # genuinely new entity: create it, but say so, and check the name with Otto
                print(f"NEW {label} {value!r} created for {claim['claim_id']} - confirm the name with Otto")
                tx.run(f"MERGE (:{label} {{{key}: $v}})", v=value).consume()
            return label, key, value

        s_label, s_key, s_val = resolve_node("subject")
        o_label, o_key, o_val = resolve_node("object")
        match = f"""
            MATCH (c:Claim {{claim_id: $claim_id}}),
                  (s:{s_label} {{{s_key}: $s_val}}), (o:{o_label} {{{o_key}: $o_val}})
        """
        params = dict(claim_id=claim["claim_id"], s_val=s_val, o_val=o_val)

        # Layer 2: the Claim points at its subject and object.
        tx.run(match + "MERGE (c)-[:HAS_SUBJECT]->(s) MERGE (c)-[:HAS_OBJECT]->(o)", **params).consume()

        # Layer 1: one coalesced direct edge per (subject, predicate, object, result_polarity)
        # (the key fixed in claim_contract.yaml / edge_constraints.yaml v2.1, issue #93). Positive and
        # negative evidence for the same pair are therefore two SEPARATE edges of the same type, so a
        # negative result is never added to the edge that carries the positive support. Polarity is
        # in the MERGE pattern, so it is part of the match; claim_ids only accumulates same-polarity
        # claims. opposing_claim_count is Stan's - do not set it here.
        # A claim whose polarity changed must leave the opposite-polarity edge first, or that edge keeps
        # counting it ("claim_ids = same polarity" in edge_constraints.yaml). Policy (Kim's proposal,
        # Rey to confirm): an edge left with no claim_ids is KEPT with n_claims = 0 rather than deleted,
        # because it may be a curated seed edge - deleting would lose the seed. Filter n_claims > 0
        # when you want only supported edges.
        tx.run(match + f"""
            MATCH (s)-[old:{predicate}]->(o)
            WHERE coalesce(old.result_polarity, 'positive') <> $polarity
              AND c.claim_id IN coalesce(old.claim_ids, [])
            SET old.claim_ids = [x IN old.claim_ids WHERE x <> c.claim_id]
            WITH old
            SET old.n_claims = size(old.claim_ids)
        """, polarity=polarity, **params).consume()
        tx.run(match + f"""
            MERGE (s)-[r:{predicate} {{result_polarity: $polarity}}]->(o)
            SET r.biolink_predicate = $biolink,
                r.claim_ids = CASE WHEN c.claim_id IN coalesce(r.claim_ids, [])
                                   THEN r.claim_ids
                                   ELSE coalesce(r.claim_ids, []) + c.claim_id END
            SET r.n_claims = size(r.claim_ids)
            SET r += $qualifiers
        """, biolink=biolink, polarity=polarity, qualifiers=qualifiers, **params).consume()

driver.close()
```

### Polarity and Biolink qualifiers (edge_constraints.yaml / claim_contract.yaml v2.1)

- **Polarity** is read from `claim["semantic_triple"].get("result_polarity", "positive")`, never from
  the top level of the claim. It is written as a Claim node property and as an edge property that is
  part of the Layer 1 MERGE key, so a negative claim gets its own edge of the same type as the
  positive one. **Query consequence:** a traversal that does not filter on `r.result_polarity`
  will count negative evidence as support. Use `WHERE r.result_polarity = 'positive'` unless you
  explicitly want both.
- **Predicate mapping entries** are a string or an object. Strings are stored unchanged in
  `r.biolink_predicate`. For objects (ACTIVATES, INHIBITS) only the `biolink_predicate` field goes there.
- **Qualifier storage decision (Kim's proposal for Rey to confirm):** qualifiers
  (`qualified_predicate`, `object_aspect_qualifier`, `object_direction_qualifier`) are written as flat
  properties on the Layer 1 edge, next to `biolink_predicate`. Neo4j cannot store a map as a property,
  so flat is the only form that keeps them queryable. They are not written on Claim nodes (they
  belong to the relationship, not to one paper's assertion) and never in claim JSON. They are
  derived from the mapping at write time, so a change to the mapping needs a re-run of the writer
  (idempotent), not a data migration per claim. Qualifiers absent from the current mapping are
  written as null, which removes a stale property left by an earlier mapping.
- **Polarity change:** if a claim's polarity changes and the writer reruns, the claim ID is first
  removed from the opposite-polarity edge. An edge left empty is kept with `n_claims = 0` (it may
  be a curated seed edge, so it is not deleted; Rey to confirm this policy). Filter
  `n_claims > 0` for supported edges only.
- **Atomic write:** the whole claim write (Claim node, EXTRACTED_FROM, HAS_SUBJECT/HAS_OBJECT,
  old-polarity removal, new edge) runs in one transaction (`with session.begin_transaction() as tx`)
  and every statement is `consume()`d. A failure part-way commits nothing, so a claim is never left
  on neither edge. Do not split these writes into separate `session.run()` calls.
- **Mapping refresh for existing edges:** rerunning the claim writer only updates the edge that
  claim lands on. A retained empty edge (for example the old positive edge after a polarity flip),
  or any edge no claim touches again, keeps the old `biolink_predicate` and qualifiers after a
  `predicate_mapping` change. When the mapping for a predicate changes, also run this once per
  changed predicate. It touches only the Biolink fields, never `claim_ids`, `n_claims`, polarity or
  seed properties, and it is safe on seed edges:
  ```python
  tx.run(f"MATCH ()-[r:{predicate}]->() SET r.biolink_predicate = $biolink SET r += $qualifiers",
         biolink=biolink, qualifiers=qualifiers).consume()
  ```
- **Legacy edges:** edges written by migration 008 have no `result_polarity`. The MERGE above does
  not match them, so it would create a duplicate positive edge. Before the first v2.1 write, run a
  one-time backfill migration:
  `MATCH ()-[r]->() WHERE r.claim_ids IS NOT NULL AND r.result_polarity IS NULL SET r.result_polarity = 'positive';`
  and, in the same migration, for Claim nodes written earlier (accepted claims may never be
  rewritten, so they would otherwise never get the property):
  `MATCH (c:Claim) WHERE c.result_polarity IS NULL SET c.result_polarity = 'positive';`
  Migration 008 now performs the edge half of this itself for the edge types it writes (ASSOCIATED_WITH,
  ENCODES, FOUND_IN, HOMOLOGOUS_TO, TREATS): it stamps `result_polarity = 'positive'` on older edges, and
  its direct-edge `MERGE` is keyed on positive polarity and skipped for any claim whose Claim node says
  negative. That matters because `bootstrap.py` reruns 008 on every bootstrap: a claim the writer has
  moved to the negative edge is never put back on the positive one. The Claim-node statement above and
  any edge type outside that list still need the migration for the new fields.
- **Failure mode to watch:** an entry in `edge_types` with a Biolink predicate but no
  `predicate_mapping` entry raises the "not a v2.0 predicate" error above - send it back to Otto
  rather than adding a mapping here. The CI mapping checker also reports this case.

If the claim's `related_nodes` entry doesn't carry enough info to MERGE on
the schema's real key, go back to Dirk/Otto before writing it — a malformed
MERGE key creates duplicate nodes instead of
matching an existing one.

**Always `MERGE`, never `CREATE`**, for both nodes and edges — the graph must
stay idempotent so bootstrap/migrations can re-run safely.

## Migration file format

New node labels or edge types require a GitHub issue **and Rey's approval
first** (`DESIGN.md` constraint) — do not just add one because a claim seems
to need it.

Once approved, add a numbered file to `knowledge_graph/migrations/`:

```
knowledge_graph/migrations/004_add_biomarker_label.cypher
```

```cypher
// Migration 004: add Biomarker node label (approved in issue #N by @rey)
// Idempotent — safe to re-run.
CREATE CONSTRAINT biomarker_name IF NOT EXISTS
FOR (b:Biomarker) REQUIRE b.name IS UNIQUE;
```

- Number sequentially after the highest existing migration.
- Use `MERGE`/`IF NOT EXISTS` only — `bootstrap.py` runs every migration file
  in order on every bootstrap, so a non-idempotent statement breaks future
  runs.
- Never edit a migration file after it has run against the shared dev graph
  or CI — add a new migration instead.
- Reference the approving issue number in a comment at the top of the file.

## Graph query patterns

```cypher
// All accepted claims ordered by evidence strength (see
// knowledge_graph/queries/claims_by_evidence.cypher for the saved version)
MATCH (c:Claim {status: 'accepted'})
RETURN c.claim_id, c.claim_text, c.evidence_strength, c.claim_type
ORDER BY c.evidence_strength DESC;

// Check whether a claim already exists before creating a new one
// (AGENTS.md communication convention — ALWAYS do this first)
MATCH (c:Claim {claim_text: $text}) RETURN c;

// Traverse downstream from NF1 (see pathway_traversal.cypher)
MATCH path = (nf1:Gene {symbol: 'NF1'})-[:ENCODES]->(p:Protein)
             -[:INHIBITS|ACTIVATES*1..3]->(downstream)
RETURN path LIMIT 25;
```

Save new, reusable queries you write under `knowledge_graph/queries/` as
`.cypher` files (not ad-hoc in a notebook) so other agents can find them.

## Reserving claim IDs

Never hand-assign a `claim_id`. Always:
```python
from knowledge_graph.queries.reserve_claim_id import next_claim_id
with driver.session() as session:
    cid = next_claim_id(session)   # e.g. "C0042" — atomic via apoc.lock.nodes()
```
This requires APOC to be installed on the Neo4j server (it's a server plugin,
not a pip package — already enabled locally and in CI).

## Common pitfalls

1. **Schema integrity first.** Check `scientific-governance/scientific-claim-rules/node_schemas.yaml` for
   `required`/`unique_on` properties and `scientific-governance/scientific-claim-rules/edge_constraints.yaml`
   for valid `from`/`to` label pairs before writing any node or edge — these
   files are the trusted contract, and a write that violates them (even if
   Neo4j itself allows it, since it's schema-less) breaks graph integrity
   that `scientific-governance/claim-validation-harness/approval_checker.py` checks for.
2. **No ad-hoc node types or edge types.** If a claim needs a label or
   relationship not in `DESIGN.md`'s 13 node types / 20 edge types, that's a
   schema change — open the issue and get Rey's approval before writing
   anything, even in a dev/test graph.
3. **Query before you write.** `AGENTS.md`: "Never duplicate a claim already
   in the graph — query first." The same applies to entities — MERGE
   (not CREATE) is how you avoid duplicate Gene/Protein/Disease nodes across
   claims written by different runs.
4. **Commit your migration, not just run it against the live graph.** A
   Cypher change that only exists in the Neo4j instance you ran it in is
   invisible to CI's bootstrap and to anyone who re-clones the repo.

## Writing refuted claims to Neo4j

Claims with `rejection_class: biological` are **not discarded** — the biology
was judged wrong or unsupported, but that is itself a scientific fact worth
preserving. Write them to the graph with `status: refuted`.

**When to write:** Rey sets status=refuted and rejection_class=biological.
Graude opens a `[KIM]` issue. Kim writes the node.

**Pattern — same as accepted claims, with two differences:**

```python
# 1. Set status=refuted on the Claim node (not "accepted")
session.run("""
    MERGE (c:Claim {claim_id: $claim_id})
    SET c.claim_text   = $claim_text,
        c.status       = 'refuted',
        c.rejection_class = 'biological',
        c.rejection_reason = $rejection_reason,
        c.curated_by   = $curated_by,
        c.curation_date = $curation_date
""", **claim)

# 2. EXTRACTED_FROM edge to Publication (same as accepted)
session.run("""
    MATCH (c:Claim {claim_id: $cid})
    MERGE (p:Publication {pmid: $pmid})
    MERGE (c)-[:EXTRACTED_FROM]->(p)
""", cid=claim["claim_id"], pmid=claim["source_pmid"])

# 3. CONTRADICTS edge to any conflicting accepted Claim (optional but preferred)
#    Only add if Rey identified a specific conflicting claim.
session.run("""
    MATCH (refuted:Claim {claim_id: $refuted_id})
    MATCH (accepted:Claim {claim_id: $accepted_id, status: 'accepted'})
    MERGE (refuted)-[:CONTRADICTS]->(accepted)
""", refuted_id="C0004", accepted_id="C0001")
```

**Do NOT write HAS_SUBJECT / HAS_OBJECT or a direct entity edge** for refuted
claims — they connect a claim to the entities it describes, and a refuted claim's
entity links are scientifically unreliable. EXTRACTED_FROM (source) and
CONTRADICTS (conflict) are sufficient. (ABOUT, which these replace, is retired.)

**Migration file naming:** use the same `NNN_description.cypher` pattern as
accepted claims. Mark it clearly:
```
knowledge_graph/migrations/005_refuted_C0004.cypher
```

## Commit

```
git commit -m "feat(graph): write C0042 to Neo4j, migration 004"
```

## GitHub commenting rules

- **No `@handle` syntax anywhere** — not in issue comments, PR bodies, PR titles,
  or review comments. It fires email notifications to real people. Refer to
  teammates by name: Gregory, Rey, Graude, Otto, Dirk, Stan, Kim, Emily.
- Comments are factual status records for Gregory to read. Keep them concise:
  what was done, what IDs were assigned, what failed and why.
- Use `message_agent` (Hermes) for all agent-to-agent coordination — GitHub is
  for humans to track the science, not for agents to talk to each other.
