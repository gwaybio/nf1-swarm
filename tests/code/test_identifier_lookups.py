"""scripts/identifier_lookups.py: each lookup against small recorded-shape answers, plus a live check.

Run:  uv run --extra dev pytest tests/code/test_identifier_lookups.py -q
Fully offline. The answers below have the shape of the real ones (checked live); the labels are the real labels.
"""
import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent.parent
_SPEC = importlib.util.spec_from_file_location("identifier_lookups", ROOT / "scripts" / "identifier_lookups.py")
il = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(il)
LABELS = yaml.safe_load((ROOT / "scientific-governance" / "scientific-claim-rules" / "claim_contract.yaml").read_text())["evidence_types"]


def ols(obo_id, label, obsolete=False):
    return {"_embedded": {"terms": [{"obo_id": obo_id, "label": label, "is_obsolete": obsolete}]}}


def answer(url):
    if "esummary" in url:
        key = url.rsplit("id=", 1)[1]
        names = {"9606": "Homo sapiens", "10090": "Mus musculus", "559292": "Saccharomyces cerevisiae S288C"}
        return {"result": {"uids": [key], key: ({"uid": key, "taxid": int(key), "scientificname": names[key]} if key in names
                                                  else {"uid": key, "error": "cannot get document summary"})}}
    if "cellosaurus" in url:
        if "CVCL_8916" not in url:
            raise il.NotFound("HTTP 404")
        return {"Cellosaurus": {"cell-line-list": [{"accession-list": [{"type": "primary", "value": "CVCL_8916"}],
                                                      "name-list": [{"type": "identifier", "value": "ST88-14"},
                                                                    {"type": "synonym", "value": "ST88.14"}]}]}}
    if "alliancegenome" in url:
        if "MGI:1857712" not in url:
            raise il.NotFound("HTTP 400")
        return {"allele": {"primaryExternalId": "MGI:1857712", "alleleSymbol": {"formatText": "Nr5a1<tm1Enl>"}}}
    if "/cl/" in url and "CL_0002573" in url:
        return ols("CL:0002573", "Schwann cell")
    if "/uberon/" in url and "UBERON_0001021" in url:
        return ols("UBERON:0001021", "nerve")
    if "/obi/" in url and "OBI_0000070" in url:
        return ols("OBI:0000070", "assay")
    if "/eco/" in url:
        eco = url.split("%2FECO_")[1]
        key = "ECO:" + eco
        if key in LABELS:
            return ols(key, LABELS[key])
        if eco == "9999998":
            return ols("ECO:9999998", "old term", obsolete=True)
    return {"_embedded": {"terms": []}}


CASES = [("organism_id", "NCBITaxon:9606", "Homo sapiens"), ("organism_id", "NCBITaxon:559292", "Saccharomyces cerevisiae S288C"),
         ("cell_line_id", "CVCL_8916", "ST88-14"), ("cell_type_id", "CL:0002573", "Schwann cell"),
         ("tissue_id", "UBERON:0001021", "nerve"), ("assay_id", "OBI:0000070", "assay"),
         ("genotype_id", "MGI:1857712", "Nr5a1<tm1Enl>"), ("evidence_type", "ECO:0000178", "in vivo assay evidence")]


@pytest.mark.parametrize("field, identifier, label", CASES)
def test_each_identifier_resolves_to_its_label(field, identifier, label):
    assert il.lookup(field, identifier, answer) == label


@pytest.mark.parametrize("field, identifier", [("organism_id", "NCBITaxon:123"), ("cell_line_id", "CVCL_NOPE"),
                                                 ("cell_type_id", "CL:9999999"), ("tissue_id", "UBERON:9999999"),
                                                 ("assay_id", "OBI:9999999"), ("genotype_id", "MGI:1"),
                                                 ("evidence_type", "ECO:9999999"), ("evidence_type", "ECO:9999998")])
def test_an_unknown_or_obsolete_identifier_is_not_found(field, identifier):
    with pytest.raises(il.NotFound):
        il.lookup(field, identifier, answer)


@pytest.mark.parametrize("field, bad", [("organism_id", "9606"), ("organism_id", "NCBITaxon:human"), ("cell_line_id", "8916"),
                                         ("cell_type_id", "UBERON:0002573"), ("tissue_id", "CL:0001021"), ("assay_id", "OBI:"),
                                         ("genotype_id", "1857712"), ("evidence_type", "clinical_study"), ("organism_id", None)])
def test_a_malformed_identifier_is_refused_before_any_request(field, bad):
    def never(url):
        raise AssertionError("a request was made")
    with pytest.raises(ValueError):
        il.lookup(field, bad, never)


def test_an_unknown_field_is_refused():
    with pytest.raises(ValueError, match="unknown identifier field"):
        il.lookup("tissue", "UBERON:0001021", answer)


@pytest.mark.parametrize("bad", [{}, {"result": None}, {"_embedded": {"terms": [{"obo_id": "CL:0002573", "label": ""}]}}])
def test_an_unusable_answer_is_cannot_run_never_a_label(bad):
    with pytest.raises((il.CannotRun, il.NotFound)):
        il.lookup("cell_type_id", "CL:0002573", lambda url: bad)


def test_a_claim_is_checked_field_by_field():
    claim = {"organism_id": "NCBITaxon:10090", "cell_line_id": "CVCL_8916", "cell_type_id": "CL:0002573", "tissue_id": "UBERON:0001021",
             "genotype_id": "MGI:1857712", "assay_id": "OBI:0000070", "evidence_type": "ECO:0000179", "organism": "mouse"}
    found, problems = il.check_claim(claim, answer, LABELS)
    assert problems == [] and {f for f, _, _ in found} == set(il.FIELDS)


def test_a_claim_with_a_bad_identifier_reports_it_and_keeps_going():
    found, problems = il.check_claim({"organism_id": "NCBITaxon:123", "tissue_id": "UBERON:0001021", "cell_line_id": "8916"}, answer, LABELS)
    assert [f for f, _, _ in found] == ["tissue_id"] and len(problems) == 2
    assert any(p.startswith("organism_id:") for p in problems) and any(p.startswith("cell_line_id:") for p in problems)


def test_the_eco_label_must_equal_the_contracts_exact_label():
    wrong = dict(LABELS, **{"ECO:0000180": "clinical study"})
    found, problems = il.check_claim({"evidence_type": "ECO:0000180"}, answer, wrong)
    assert len(problems) == 1 and "clinical study evidence" in problems[0]


def test_a_claim_with_no_identifier_makes_no_request():
    def never(url):
        raise AssertionError("a request was made")
    assert il.check_claim({"claim_text": "x", "organism": "mouse", "assay": "GTPase assay", "cell_type_id": None}, never, LABELS) == ([], [])


def test_the_cli_exit_codes(tmp_path, capsys):
    assert il.main(["organism_id", "NCBITaxon:9606"], fetch=answer) == 0
    assert "Homo sapiens" in capsys.readouterr().out
    assert il.main(["cell_type_id", "CL:9999999"], fetch=answer) == 1

    def boom(url):
        raise il.CannotRun("URLError: no network")
    assert il.main(["organism_id", "NCBITaxon:9606"], fetch=boom) == 2
    p = tmp_path / "c.json"
    p.write_text('{"tissue_id": "UBERON:0001021"}')
    assert il.main(["--claim", str(p)], fetch=answer) == 0


def test_the_contract_labels_are_the_eight_exact_ones():
    assert LABELS == {"ECO:0000180": "clinical study evidence", "ECO:0000179": "animal model system study evidence",
                      "ECO:0000178": "in vivo assay evidence", "ECO:0000181": "in vitro assay evidence",
                      "ECO:0007672": "computational evidence", "ECO:0000044": "sequence similarity evidence",
                      "ECO:0000034": "author statement without traceable support",
                      "ECO:0000033": "author statement supported by traceable reference"}
