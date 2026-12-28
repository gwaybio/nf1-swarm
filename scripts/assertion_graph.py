#!/usr/bin/env python3
"""Shared deterministic Assertion graph compiler & parity traversal helpers (H6).

Compiles accepted Assertions from `assertions/accepted/*.json` into equivalent logical
nodes and relationships in both LadybugDB (primary) and Neo4j (secondary mirror):

  - Node:  (:Assertion {id, question, statement, scope, verdict, independent_study_count, status, corpus_commit})
  - Edge:  (:Assertion)-[:CITES_CLAIM {role, contribution}]->(:Claim)
  - Edge:  (:Assertion)-[:SUPERSEDES]->(:Assertion)

Design invariant (#5650 H6):
  - Never duplicates biological triples; Assertions connect strictly to Claim nodes.
  - Works identically for triple-bearing and claim-only claims.
  - Identical Cypher queries yield equivalent logical IDs, roles, and source paths on both
    LadybugDB and Neo4j.
"""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ASSERTIONS_ACCEPTED = REPO_ROOT / "assertions" / "accepted"


def load_accepted_assertions(assertions_dir: Path = DEFAULT_ASSERTIONS_ACCEPTED) -> list[dict]:
    """Load accepted/superseded Assertion JSON files in deterministic ID order."""
    if not assertions_dir.is_dir():
        return []
    records: list[dict] = []
    for fpath in sorted(assertions_dir.glob("A*.json")):
        data = json.loads(fpath.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("status") in ("accepted", "superseded"):
            records.append(data)
    return records


def make_assertion_plan(assertions: list[dict]) -> dict:
    """Build a database-agnostic compilation plan for both LadybugDB and Neo4j."""
    nodes: list[dict] = []
    cites_edges: list[dict] = []
    supersedes_edges: list[dict] = []

    for rec in assertions:
        aid = rec["assertion_id"]
        nodes.append(
            {
                "id": aid,
                "question": rec["question"],
                "statement": rec["statement"],
                "scope": rec["scope"],
                "verdict": rec["verdict"],
                "independent_study_count": int(rec["independent_study_count"]),
                "status": rec["status"],
                "corpus_commit": rec["derivation"]["corpus_commit"],
            }
        )
        for item in rec.get("argument") or []:
            cites_edges.append(
                {
                    "assertion_id": aid,
                    "claim_id": item["claim_id"],
                    "role": item["role"],
                    "contribution": item["contribution"],
                }
            )
        if rec.get("supersedes"):
            supersedes_edges.append({"newer_id": aid, "older_id": rec["supersedes"]})

    return {
        "nodes": nodes,
        "cites_edges": cites_edges,
        "supersedes_edges": supersedes_edges,
    }


def apply_assertion_plan_ladybug(conn, plan: dict) -> dict[str, int]:
    """Create Assertion schema (if needed) and load plan into LadybugDB."""
    if not plan["nodes"]:
        return {"assertions": 0, "cites_claim": 0, "supersedes": 0}

    conn.execute(
        "CREATE NODE TABLE IF NOT EXISTS Assertion("
        "id STRING PRIMARY KEY, question STRING, statement STRING, scope STRING, "
        "verdict STRING, independent_study_count INT64, status STRING, corpus_commit STRING)"
    )
    conn.execute(
        "CREATE REL TABLE IF NOT EXISTS CITES_CLAIM("
        "FROM Assertion TO Claim, role STRING, contribution STRING)"
    )
    conn.execute("CREATE REL TABLE IF NOT EXISTS SUPERSEDES(FROM Assertion TO Assertion)")

    for n in plan["nodes"]:
        conn.execute(
            "MERGE (a:Assertion {id: $id}) "
            "SET a.question = $question, a.statement = $statement, a.scope = $scope, "
            "a.verdict = $verdict, a.independent_study_count = $independent_study_count, "
            "a.status = $status, a.corpus_commit = $corpus_commit",
            n,
        )
    for e in plan["cites_edges"]:
        conn.execute(
            "MATCH (a:Assertion {id: $assertion_id}), (c:Claim {claim_id: $claim_id}) "
            "CREATE (a)-[:CITES_CLAIM {role: $role, contribution: $contribution}]->(c)",
            e,
        )
    for s in plan["supersedes_edges"]:
        conn.execute(
            "MATCH (a:Assertion {id: $newer_id}), (b:Assertion {id: $older_id}) "
            "CREATE (a)-[:SUPERSEDES]->(b)",
            s,
        )
    return {
        "assertions": len(plan["nodes"]),
        "cites_claim": len(plan["cites_edges"]),
        "supersedes": len(plan["supersedes_edges"]),
    }


def apply_assertion_plan_neo4j(tx, plan: dict) -> dict[str, int]:
    """Load the exact same Assertion plan into Neo4j inside an open transaction."""
    if not plan["nodes"]:
        return {"assertions": 0, "cites_claim": 0, "supersedes": 0}

    tx.run(
        "UNWIND $rows AS row "
        "MERGE (a:Assertion {id: row.id}) "
        "SET a.question = row.question, a.statement = row.statement, a.scope = row.scope, "
        "a.verdict = row.verdict, a.independent_study_count = row.independent_study_count, "
        "a.status = row.status, a.corpus_commit = row.corpus_commit",
        rows=plan["nodes"],
    )
    if plan["cites_edges"]:
        tx.run(
            "UNWIND $rows AS row "
            "MATCH (a:Assertion {id: row.assertion_id}), (c:Claim {claim_id: row.claim_id}) "
            "CREATE (a)-[:CITES_CLAIM {role: row.role, contribution: row.contribution}]->(c)",
            rows=plan["cites_edges"],
        )
    if plan["supersedes_edges"]:
        tx.run(
            "UNWIND $rows AS row "
            "MATCH (a:Assertion {id: row.newer_id}), (b:Assertion {id: row.older_id}) "
            "CREATE (a)-[:SUPERSEDES]->(b)",
            rows=plan["supersedes_edges"],
        )
    return {
        "assertions": len(plan["nodes"]),
        "cites_claim": len(plan["cites_edges"]),
        "supersedes": len(plan["supersedes_edges"]),
    }


# Equivalent Cypher traversal queries valid on BOTH LadybugDB and Neo4j (H6 parity contract)
CYPHER_ASSERTIONS_FOR_ENTITY = (
    "MATCH (a:Assertion)-[r:CITES_CLAIM]->(c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(e {id: $entity_id}) "
    "RETURN DISTINCT a.id AS assertion_id, a.verdict AS verdict, a.status AS status, "
    "c.claim_id AS claim_id, r.role AS role "
    "ORDER BY a.id, c.claim_id"
)

CYPHER_ASSERTION_TO_SOURCES = (
    "MATCH (a:Assertion {id: $assertion_id})-[r:CITES_CLAIM]->(c:Claim)-[:EXTRACTED_FROM]->(p:Publication) "
    "RETURN a.id AS assertion_id, c.claim_id AS claim_id, r.role AS role, "
    "r.contribution AS contribution, p.pmid AS pmid "
    "ORDER BY c.claim_id"
)

CYPHER_DEPENDENT_ASSERTIONS_FOR_CLAIM = (
    "MATCH (a:Assertion)-[r:CITES_CLAIM]->(c:Claim {claim_id: $claim_id}) "
    "RETURN a.id AS assertion_id, a.verdict AS verdict, a.status AS status, r.role AS role "
    "ORDER BY a.id"
)
