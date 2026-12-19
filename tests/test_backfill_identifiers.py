"""backfill_identifiers: bare PMIDs and DOIs get their prefix; anything else is reported, not repaired. Offline."""
import pytest
from backfill_support import load_script

bi = load_script("backfill_identifiers")


def run(claim):
    return bi.transform(dict(claim), {})


def test_bare_values_are_prefixed():
    c, notes = run({"source_pmid": "2116237", "source_doi": "10.1016/0092-8674(90)90024-9", "cited_pmids": ["29215653"]})
    assert (c["source_pmid"], c["source_doi"], c["cited_pmids"]) == ("PMID:2116237", "DOI:10.1016/0092-8674(90)90024-9", ["PMID:29215653"])
    assert notes == []


def test_it_is_idempotent():
    once, _ = run({"source_pmid": "2116237", "source_doi": "10.1/x", "cited_pmids": ["123456"]})
    assert run(once)[0] == once


@pytest.mark.parametrize("field, bad", [("source_pmid", "PMID 2116237"), ("source_doi", "doi.org/10.1/x"), ("source_doi", "11.1/x")])
def test_an_unrecognised_value_is_left_alone_and_reported(field, bad):
    c, notes = run({field: bad})
    assert c[field] == bad and len(notes) == 1 and field in notes[0]["message"]


def test_null_and_absent_fields_stay_that_way():
    assert run({"source_pmid": "1", "source_doi": None})[0] == {"source_pmid": "PMID:1", "source_doi": None}
