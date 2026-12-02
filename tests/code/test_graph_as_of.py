"""as_of slicing logic of scripts/graph_as_of.py, on synthetic data (no database)."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("graph_as_of", Path(__file__).resolve().parents[2] / "scripts" / "graph_as_of.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

DATA = {
    "claims": {"C1": {"year": 1990}, "C2": {"year": 2020}, "C3": {"year": None}, "C4": {"year": 2021}},
    "edges": [
        {"alabel": "Gene", "a": "A", "type": "ENCODES", "polarity": "positive", "blabel": "Protein", "b": "B", "claim_ids": ["C1", "C2"]},
        {"alabel": "Drug", "a": "D", "type": "TREATS", "polarity": "positive", "blabel": "Disease", "b": "X", "claim_ids": ["C2"]},
        {"alabel": "Drug", "a": "D", "type": "TREATS", "polarity": "negative", "blabel": "Disease", "b": "X", "claim_ids": ["C4"]},
        {"alabel": "Gene", "a": "A", "type": "FOUND_IN", "polarity": "positive", "blabel": "Gene", "b": "Z", "claim_ids": ["C3"]},
        {"alabel": "Gene", "a": "A", "type": "EMPTY", "polarity": "positive", "blabel": "Gene", "b": "Z", "claim_ids": []},
    ],
    "links": [{"claim": "C1", "label": "Gene", "name": "A"}, {"claim": "C4", "label": "Disease", "name": "X"}],
    "nodes_all": [{"label": "Gene", "name": "A"}, {"label": "Protein", "name": "B"}, {"label": "Gene", "name": "Z"}, {"label": "Pathway", "name": "P"}],
    "seed_edges": [{"alabel": "Protein", "a": "B", "type": "PART_OF", "blabel": "Pathway", "b": "P"}],
}


def test_edge_in_slice_needs_one_claim_at_or_before_cutoff():
    s = g.as_of(1995, DATA)
    assert [e["edge"] for e in s["edges"]] == ["Gene:A -ENCODES[positive]-> Protein:B"]
    assert s["edges"][0]["slots_in_slice"] == 1 and s["edges"][0]["slots_total"] == 2 and s["edges"][0]["first_year"] == 1990


def test_slots_grow_and_polarity_stays_separate():
    s = g.as_of(2020, DATA)
    assert s["edges"][0]["slots_in_slice"] == 2
    assert {e["edge"] for e in s["edges"]} == {"Gene:A -ENCODES[positive]-> Protein:B", "Drug:D -TREATS[positive]-> Disease:X"}
    s21 = g.as_of(2021, DATA)
    assert "Drug:D -TREATS[negative]-> Disease:X" in {e["edge"] for e in s21["edges"]}


def test_undated_claims_are_reported_and_never_counted():
    s = g.as_of(2030, DATA)
    assert s["undated_claims"] == ["C3"] and "C3" not in s["claim_ids"]
    assert not any("FOUND_IN" in e["edge"] for e in s["edges"])


def test_seed_nodes_and_edges_are_in_no_slice():
    u = g.undated(DATA)
    assert u["edges"] == ["Protein:B -PART_OF-> Pathway:P"] and u["nodes"] == ["Pathway:P"]
    assert "Pathway:P" not in g.as_of(2030, DATA)["nodes"]
