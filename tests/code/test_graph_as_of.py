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


APPROVAL = dict(DATA)
APPROVAL["edges"] = DATA["edges"] + [
    {"alabel": "Drug", "a": "S", "type": "TREATS", "polarity": "positive", "blabel": "Disease", "b": "X", "claim_ids": [], "approval_date": "2020-04-10"},
    {"alabel": "Drug", "a": "M", "type": "TREATS", "polarity": "positive", "blabel": "Disease", "b": "X", "claim_ids": [], "approval_date": "2025-02-11"},
]


def test_edge_with_approval_date_and_no_claims_is_dated_by_it():
    names = lambda y: {e["edge"]: e for e in g.as_of(y, APPROVAL)["edges"]}
    assert "Drug:S -TREATS[positive]-> Disease:X" not in names(2019)
    e = names(2020)["Drug:S -TREATS[positive]-> Disease:X"]
    assert e["first_year"] == 2020 and e["dated_by"] == "approval_date" and e["slots_in_slice"] == 0
    assert "Drug:M -TREATS[positive]-> Disease:X" not in names(2024)
    assert "Drug:M -TREATS[positive]-> Disease:X" in names(2025)
    assert {"Drug:S", "Disease:X"} <= set(g.as_of(2020, APPROVAL)["nodes"])


def test_edge_with_claims_is_dated_by_claims_not_approval_date():
    data = dict(APPROVAL)
    data["edges"] = [dict(DATA["edges"][0], approval_date="1900-01-01")]
    e = g.as_of(1995, data)["edges"][0]
    assert e["dated_by"] == "claims" and e["first_year"] == 1990


def test_claim_year_prefers_its_own_source_year_and_falls_back_to_the_publication_year():
    claims = {"A": {"source_year": 2001, "year": 1990},      # own year wins over the publication year
              "B": {"source_year": None, "year": 1995},      # today's graph: no source_year on the node, publication year
              "C": {"year": 1999},                           # key absent, same fallback
              "D": {"source_year": None, "year": None},      # neither: undated
              "E": {"source_year": "2010", "year": None}}    # a string year is read as an integer
    assert [g._year(claims, c) for c in "ABCDE"] == [2001, 1995, 1999, None, 2010]
    assert g._year(claims, "missing") is None


def test_slice_uses_own_source_year_when_present():
    data = dict(DATA, claims={"C1": {"source_year": 2005, "year": 1990}, "C2": {"year": 2020}, "C3": {"year": None}, "C4": {"year": 2021}})
    assert "Gene:A -ENCODES[positive]-> Protein:B" not in {e["edge"] for e in g.as_of(1995, data)["edges"]}
    s = g.as_of(2005, data)
    e = {x["edge"]: x for x in s["edges"]}["Gene:A -ENCODES[positive]-> Protein:B"]
    assert e["first_year"] == 2005 and e["slots_in_slice"] == 1


def test_entity_name_falls_back_to_id_and_claims_are_not_asked_for_a_predicate():
    """An entity the builder made with its id only has no name, symbol, hpo_id, nct_id or pmid: its id names it.
    Claim nodes no longer carry a predicate property, so the load query must not read one."""
    assert g.NAME.split(",")[-1].strip().rstrip(")") == "x.id"
    assert g._name("a").endswith("a.id)")
    import inspect
    assert "c.predicate" not in inspect.getsource(g.load)
