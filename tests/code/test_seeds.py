"""Seed Cypher stays consistent with the contract's TREATS strength rule (offline, reads files only).

Run:  uv run --extra dev pytest tests/code/test_seeds.py -q
The replay of seeds and migrations against Neo4j is done by hand in a rolled-back transaction.
"""
import re
from pathlib import Path

import yaml

REPO = Path(__file__).parent.parent.parent
SEEDS = sorted((REPO / "knowledge_graph" / "seeds").glob("*.cypher"))
CONTRACT = yaml.safe_load((REPO / "scientific-governance/scientific-claim-rules/claim_contract.yaml").read_text())
EDGES = yaml.safe_load((REPO / "scientific-governance/scientific-claim-rules/edge_constraints.yaml").read_text())


def code(path):
    return "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("//"))


def test_no_seed_asserts_the_predicate_the_strength_rule_guards():
    guarded = CONTRACT["treats_strength_threshold"]["predicate"]
    hits = [p.name for p in SEEDS if re.search(rf"\[\w*:{guarded}\b", code(p))]
    assert hits == [], f"seed edges of type {guarded} have no claim strength to meet the threshold: {hits}"


def test_the_selumetinib_seed_edge_is_the_alternative_predicate_with_its_biolink_fields():
    alt = CONTRACT["treats_strength_threshold"]["alternative_predicate"]
    text = code(REPO / "knowledge_graph/seeds/03_treatments.cypher")
    m = re.search(rf"MERGE \(a\)-\[r:{alt} \{{result_polarity: 'positive'\}}\]->\(d\)\s*SET r\.biolink_predicate = '([^']+)'", text)
    assert m, "the seed edge must be polarity-keyed like the migrations' direct edges"
    assert m.group(1) == EDGES["predicate_mapping"][alt] if isinstance(EDGES["predicate_mapping"][alt], str) \
        else EDGES["predicate_mapping"][alt]["biolink_predicate"]


def test_the_seed_disease_node_is_keyed_like_migration_003_so_no_duplicate_is_created():
    seed = code(REPO / "knowledge_graph/seeds/03_treatments.cypher")
    mig = code(next((REPO / "knowledge_graph/migrations").glob("003_*.cypher")))
    key = "MERGE (d:Disease {name: 'Plexiform neurofibroma'})"
    assert key in seed
    assert "MERGE (n:Disease {name: 'Plexiform neurofibroma'}) SET n.mondo_id = 'MONDO:0003304'" in mig
    assert "SET d.mondo_id = 'MONDO:0003304'" in seed
