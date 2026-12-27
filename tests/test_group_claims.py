"""Grouping is deterministic, traceable and keeps claims without triples. It does not test scientific relevance."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import group_claims as g


def claim(cid, text, pmid, nodes=(), triple=None, notes=""):
    return {"claim_id": cid, "claim_text": text, "source_pmid": pmid, "source_title": "", "notes": notes,
            "related_nodes": [{"identifier": n} for n in nodes],
            "semantic_triple": triple and {"subject_id": triple[0], "object_id": triple[1]}}


RECORDS = {r["claim_id"]: r for r in [
    claim("C1", "lovastatin attention outcome null", "1", ["D:1"], notes="NCT00000001"),
    claim("C2", "lovastatin attention reliability poor", "1", ["D:1"]),
    claim("C3", "lovastatin attention reanalysis", "2", ["D:1", "T:1"], notes="nct00000001"),
    claim("C4", "kinase binding assay", "3", ["A", "B"], ("A", "B")),
    claim("C5", "kinase growth assay", "4", ["B", "E"], ("B", "E")),
    claim("C6", "kinase growth without a triple", "5", ["B", "E"]),
    claim("C10", "unrelated skeletal finding", "6", ["Z"]),
]}


@pytest.fixture
def corpus():
    return g.Corpus(RECORDS)


def ids(rows):
    return [x for x, _ in rows]


def test_study_separates_same_paper_from_same_trial(corpus):
    assert g.study(corpus, "C1") == [("C2", "same paper"), ("C3", "same trial")]


def test_entities_by_claim_and_by_identifier(corpus):
    assert ids(g.entities(corpus, "C1")) == ["C2", "C3"]
    assert ids(g.entities(corpus, wanted=["D:1", "T:1"])) == ["C3"]
    assert g.entities(corpus, wanted=["missing"]) == []


def test_hub_entities_do_not_group(corpus, monkeypatch):
    monkeypatch.setattr(g, "HUB_CLAIMS", 2)
    assert g.entities(corpus, "C1") == []


def test_paths_reach_the_next_relationship_and_claims_without_triples(corpus):
    assert {"C5", "C6"} <= set(ids(g.paths(corpus, "C4")))
    assert "C10" not in ids(g.paths(corpus, "C4"))


def test_text_ranks_matches_and_omits_the_rest(corpus):
    assert ids(g.text(corpus, "attention reliability"))[0] == "C2"
    assert "C10" not in ids(g.text(corpus, "attention reliability"))


def test_clusters_are_disjoint_bounded_and_independent_of_file_order(corpus):
    found = g.clusters(corpus, 2, 0.0)
    members = [x for group in found for x in group]
    assert found and len(members) == len(set(members)) and max(map(len, found)) <= 2
    assert found == g.clusters(g.Corpus(dict(reversed(RECORDS.items()))), 2, 0.0)


def test_command_reports_method_arguments_and_revision(monkeypatch, capsys):
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    g.main(["study", "--claim", "C1", "--limit", "1"])
    out = json.loads(capsys.readouterr().out)
    assert (out["method"], out["revision"], out["total"]) == ("study", "f" * 40, 2)
    assert out["arguments"] == {"claim": "C1", "limit": 1}
    assert [x["claim_id"] for x in out["claims"]] == ["C2"]


@pytest.mark.parametrize("argv", [["study"], ["text", "--query", "the of"], ["entities"], ["study", "--claim", "C999"]])
def test_bad_requests_stop_with_an_error(monkeypatch, argv):
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    with pytest.raises(SystemExit):
        g.main(argv)
