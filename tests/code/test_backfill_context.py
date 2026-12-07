"""backfill_organism and backfill_graph_representation. Offline."""
import pytest
from backfill_support import load_script

bo = load_script("backfill_organism")
bg = load_script("backfill_graph_representation")


@pytest.mark.parametrize("org, taxon", [("human", "NCBITaxon:9606"), ("mouse", "NCBITaxon:10090"), ("rat", "NCBITaxon:10116"),
                                        ("zebrafish", "NCBITaxon:7955")])
def test_an_unambiguous_organism_keeps_its_text_and_gets_its_taxon(org, taxon):
    c, notes = bo.transform({"organism": org, "claim_text": "x"}, {})
    assert c["organism"] == org and c["organism_id"] == taxon and notes == []


@pytest.mark.parametrize("org", ["yeast", "drosophila", "other"])
def test_an_organism_without_a_recorded_species_gets_no_id_and_is_reported(org):
    c, notes = bo.transform({"organism": org, "claim_text": "x"}, {})
    assert c["organism"] == org and "organism_id" not in c and len(notes) == 1


def test_in_vitro_is_removed_and_reported_and_nothing_is_invented():
    c, notes = bo.transform({"organism": "in_vitro", "claim_text": "GTPase assay"}, {})
    assert "organism" not in c and "organism_id" not in c and "not an organism" in notes[0]["message"]


@pytest.mark.parametrize("text, named", [("Nf1+/- mice show X", "mice"), ("In yeast ira mutants the construct failed", "yeast"),
                                         ("GST-NF1 fusion protein hydrolysed GTP", "fusion protein")])
def test_a_claim_with_no_organism_whose_text_names_one_is_reported_not_set(text, named):
    c, notes = bo.transform({"organism": None, "claim_text": text}, {})
    assert c["organism"] is None and "organism_id" not in c and named in notes[0]["message"]


def test_a_claim_with_no_organism_and_nothing_named_is_left_silent():
    c, notes = bo.transform({"organism": None, "claim_text": "NF1 encodes neurofibromin"}, {})
    assert notes == [] and c == {"organism": None, "claim_text": "NF1 encodes neurofibromin"}


def test_graph_representation_is_removed_and_inconsistent_ones_are_reported():
    c, notes = bg.transform({"graph_representation": "claim_only", "semantic_triple": None, "related_nodes": [{"label": "Gene"}]}, {})
    assert "graph_representation" not in c and notes == []
    _, notes = bg.transform({"graph_representation": "claim_only", "semantic_triple": {"a": 1}, "related_nodes": []}, {})
    assert len(notes) == 1
    _, notes = bg.transform({"graph_representation": "direct_edge", "semantic_triple": None}, {})
    assert len(notes) == 1
    assert bg.transform({"semantic_triple": None}, {}) == ({"semantic_triple": None}, [])
