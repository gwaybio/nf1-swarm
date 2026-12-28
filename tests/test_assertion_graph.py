"""Tests for H6 Assertion graph compilation & LadybugDB traversals."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import assertion_graph as ag  # noqa: E402


def _sample_assertions() -> list[dict]:
    return [
        {
            "schema_version": "1.0.0",
            "assertion_id": "A0001",
            "status": "accepted",
            "question": "Does lovastatin improve cognition in NF1?",
            "statement": "Evidence is conflicting across pediatric RCTs and adult alertness trials.",
            "scope": "Applies to clinical NF1 cohorts; excludes mouse models.",
            "verdict": "conflicting",
            "independent_study_count": 2,
            "argument": [
                {"claim_id": "C0001", "role": "supports", "contribution": "Improved phasic alertness (claim-only)."},
                {"claim_id": "C0002", "role": "challenges", "contribution": "No primary cognitive benefit in RCT."},
            ],
            "still_open": "Subgroup responsiveness remains open.",
            "derivation": {
                "trigger": "asked_pi",
                "corpus_commit": "0000000",
                "tools_run": [],
                "claims_read": ["C0001", "C0002"],
            },
            "curation_history": [{"event": "accepted", "agent": "Agnes", "date": "2026-12-27"}],
        },
        {
            "schema_version": "1.0.0",
            "assertion_id": "A0002",
            "status": "accepted",
            "question": "Does lovastatin improve cognition in NF1?",
            "statement": "Updated synthesis superseding A0001.",
            "scope": "Clinical NF1 cohorts.",
            "verdict": "conflicting",
            "independent_study_count": 2,
            "supersedes": "A0001",
            "argument": [
                {"claim_id": "C0001", "role": "supports", "contribution": "Alertness signal."},
                {"claim_id": "C0002", "role": "challenges", "contribution": "Null RCT primary endpoint."},
            ],
            "still_open": "Replication in adults.",
            "derivation": {
                "trigger": "claim_update",
                "corpus_commit": "0000000",
                "tools_run": [],
                "claims_read": ["C0001", "C0002"],
            },
            "curation_history": [{"event": "accepted", "agent": "Agnes", "date": "2026-12-28"}],
        },
    ]


def test_make_assertion_plan():
    plan = ag.make_assertion_plan(_sample_assertions())
    assert len(plan["nodes"]) == 2
    assert len(plan["cites_edges"]) == 4
    assert plan["supersedes_edges"] == [{"newer_id": "A0002", "older_id": "A0001"}]


def test_load_accepted_assertions_scans_verdict_subfolders_in_id_order(tmp_path: Path):
    """load_accepted_assertions discovers A*.json across verdict subfolders sorted by assertion ID."""
    samples = _sample_assertions()
    samples[0]["verdict"] = "supported"
    samples[1]["verdict"] = "conflicting"
    (tmp_path / "supported").mkdir()
    (tmp_path / "conflicting").mkdir()
    (tmp_path / "supported" / "A0001.json").write_text(json.dumps(samples[0]), encoding="utf-8")
    (tmp_path / "conflicting" / "A0002.json").write_text(json.dumps(samples[1]), encoding="utf-8")

    loaded = ag.load_accepted_assertions(tmp_path)
    assert [r["assertion_id"] for r in loaded] == ["A0001", "A0002"]


def test_ladybug_assertion_graph_and_paired_traversals(tmp_path: Path):
    """Build a mini LadybugDB with a claim-only claim + triple claim and test all 3 H6 traversals."""
    lbug = pytest.importorskip("ladybug", reason="ladybug extra not installed")
    db = lbug.Database(str(tmp_path / "test_assertions.lbug"))
    conn = lbug.Connection(db)

    conn.execute("CREATE NODE TABLE Claim(claim_id STRING PRIMARY KEY)")
    conn.execute("CREATE NODE TABLE Publication(pmid STRING PRIMARY KEY)")
    conn.execute("CREATE NODE TABLE Drug(id STRING PRIMARY KEY)")
    conn.execute("CREATE REL TABLE EXTRACTED_FROM(FROM Claim TO Publication)")
    conn.execute("CREATE REL TABLE HAS_SUBJECT(FROM Claim TO Drug)")
    conn.execute("CREATE REL TABLE HAS_OBJECT(FROM Claim TO Drug)")

    conn.execute("CREATE (:Claim {claim_id: 'C0001'}), (:Claim {claim_id: 'C0002'})")
    conn.execute("CREATE (:Publication {pmid: 'PMID:24088225'}), (:Publication {pmid: 'PMID:27158000'})")
    conn.execute("CREATE (:Drug {id: 'CHEBI:40303'})")
    # C0001 is claim-only (HAS_OBJECT only), C0002 has HAS_SUBJECT
    conn.execute("MATCH (c:Claim {claim_id:'C0001'}), (p:Publication {pmid:'PMID:24088225'}) CREATE (c)-[:EXTRACTED_FROM]->(p)")
    conn.execute("MATCH (c:Claim {claim_id:'C0002'}), (p:Publication {pmid:'PMID:27158000'}) CREATE (c)-[:EXTRACTED_FROM]->(p)")
    conn.execute("MATCH (c:Claim {claim_id:'C0001'}), (d:Drug {id:'CHEBI:40303'}) CREATE (c)-[:HAS_OBJECT]->(d)")
    conn.execute("MATCH (c:Claim {claim_id:'C0002'}), (d:Drug {id:'CHEBI:40303'}) CREATE (c)-[:HAS_SUBJECT]->(d)")

    plan = ag.make_assertion_plan(_sample_assertions())
    counts = ag.apply_assertion_plan_ladybug(conn, plan)
    assert counts == {"assertions": 2, "cites_claim": 4, "supersedes": 1}

    # 1. Entity -> Assertions (includes claim-only C0001 without double-counting)
    res1 = conn.execute(ag.CYPHER_ASSERTIONS_FOR_ENTITY, {"entity_id": "CHEBI:40303"})
    rows1 = []
    while res1.has_next():
        rows1.append(tuple(res1.get_next()))
    assert ("A0001", "conflicting", "accepted", "C0001", "supports") in rows1
    assert ("A0001", "conflicting", "accepted", "C0002", "challenges") in rows1

    # 2. Assertion -> exact Claims -> source Publications
    res2 = conn.execute(ag.CYPHER_ASSERTION_TO_SOURCES, {"assertion_id": "A0001"})
    rows2 = []
    while res2.has_next():
        rows2.append(tuple(res2.get_next()))
    assert rows2 == [
        ("A0001", "C0001", "supports", "Improved phasic alertness (claim-only).", "PMID:24088225"),
        ("A0001", "C0002", "challenges", "No primary cognitive benefit in RCT.", "PMID:27158000"),
    ]

    # 3. Reverse lookup: changed Claim -> dependent Assertions
    res3 = conn.execute(ag.CYPHER_DEPENDENT_ASSERTIONS_FOR_CLAIM, {"claim_id": "C0001"})
    rows3 = []
    while res3.has_next():
        rows3.append(tuple(res3.get_next()))
    assert [r[0] for r in rows3] == ["A0001", "A0002"]
