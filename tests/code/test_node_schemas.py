"""node_schemas.yaml: entity nodes are keyed on `id` (DESIGN.md G3a) and the Claim node follows the claim file. Offline.

Run:  uv run --extra dev pytest tests/code/test_node_schemas.py -q
"""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent.parent
NODES = yaml.safe_load((ROOT / "scientific-governance" / "scientific-claim-rules" / "node_schemas.yaml").read_text())["node_schemas"]
CLAIM_PROPS = set(json.loads((ROOT / "claims" / "schema.json").read_text())["properties"])
ENTITIES = ["Gene", "Protein", "Pathway", "Mutation", "Phenotype", "Disease", "Drug", "ClinicalTrial", "CellLine", "AnimalModel", "Dataset"]


def test_every_entity_label_is_keyed_on_id_alone_and_requires_it():
    assert set(ENTITIES) <= set(NODES)
    for label in ENTITIES:
        assert NODES[label]["unique_on"] == ["id"], label
        assert "id" in NODES[label]["required"], label


def test_publication_and_claim_keep_their_own_keys():
    assert NODES["Publication"]["unique_on"] == ["pmid", "doi"] and NODES["Publication"]["at_least_one_of"] == ["pmid", "doi"]
    assert NODES["Claim"]["unique_on"] == ["claim_id"]
    assert set(NODES) == set(ENTITIES) | {"Publication", "Claim"}


def test_the_claim_node_has_no_retired_fields_and_carries_the_context_source_date_and_provenance():
    fields = set(NODES["Claim"]["required"]) | set(NODES["Claim"]["optional"])
    assert not fields & {"extracted_by", "curated_by", "verified_by", "extraction_date", "curation_date", "graph_representation",
                         "rejection_class", "rejection_reason"}
    context = {"organism", "organism_id", "cell_line", "cell_line_id", "cell_type", "cell_type_id", "tissue", "tissue_id",
               "genotype", "genotype_id", "assay", "assay_id", "construct"}
    assert context <= fields
    assert {"source_date", "source_year", "knowledge_level", "agent_type", "evidence_type", "reinforced_by", "contradicted_by"} <= fields


def test_every_claim_node_field_is_a_claim_file_field_except_the_two_derived_lists():
    fields = set(NODES["Claim"]["required"]) | set(NODES["Claim"]["optional"])
    assert fields - CLAIM_PROPS == {"reinforced_by", "contradicted_by"}


def test_what_the_claim_file_requires_the_claim_node_requires():
    claim_required = set(json.loads((ROOT / "claims" / "schema.json").read_text())["required"])
    assert claim_required - {"curation_history"} <= set(NODES["Claim"]["required"])


def test_a_gene_grounded_only_with_its_ncbigene_curie_satisfies_the_schema():
    assert set(NODES["Gene"]["required"]) == {"id", "symbol"} and "hgnc_id" in NODES["Gene"]["optional"]
