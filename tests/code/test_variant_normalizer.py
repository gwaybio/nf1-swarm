"""scripts/variant_normalizer.py against recorded VariantValidator answers (real responses, tests/code/fixtures).

Run:  uv run --extra dev pytest tests/code/test_variant_normalizer.py -q
Fully offline.
"""
import importlib.util
import json
import urllib.parse
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
_SPEC = importlib.util.spec_from_file_location("variant_normalizer", ROOT / "scripts" / "variant_normalizer.py")
vn = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(vn)
FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 6)


def recorded(name):
    return json.loads((FIX / name).read_text())


def fake(table):
    """A fetch that answers from {submitted description: recorded answer} and records what was asked."""
    asked = []

    def fetch(url):
        desc = urllib.parse.unquote(url.split("/GRCh38/")[1].split("/mane_select")[0])
        asked.append(desc)
        if desc not in table:
            raise AssertionError(f"unexpected request {desc}")
        return table[desc]
    fetch.asked = asked
    return fetch


MANE_DIRECT = {"NM_001042492.3:c.2970_2972del": recorded("variantvalidator_nm_001042492_3_c_2970_2972del.json")}
OLD_TRANSCRIPT = {"NM_000267.3:c.4111G>A": recorded("variantvalidator_nm_000267_3_c_4111GtoA.json"),
                  "NC_000017.11:g.31258344G>A": recorded("variantvalidator_genomic_31258344GtoA_mane.json")}


def test_a_variant_on_the_mane_transcript_is_normalized_in_one_request():
    f = fake(MANE_DIRECT)
    out = vn.normalize("c.2970_2972del", "NM_001042492.3", f, TODAY)
    assert out == {"genomic_hgvs": "NC_000017.11:g.31229954_31229956del", "mane_c_hgvs": "NM_001042492.3:c.2970_2972del",
                   "mane_p_hgvs": "NP_001035957.1:p.(Met992del)", "tool": "VariantValidator",
                   "tool_version": "4.0.1.dev7+gbdab9c72f", "normalized_date": "2026-12-06"}
    assert f.asked == ["NM_001042492.3:c.2970_2972del"]


def test_an_older_transcript_is_projected_through_the_genome_so_c_numbers_shift_by_63_and_p_by_21():
    f = fake(OLD_TRANSCRIPT)
    out = vn.normalize("c.4111G>A", "NM_000267.3", f, TODAY)
    assert out["mane_c_hgvs"] == "NM_001042492.3:c.4174G>A"            # 4111 + 63
    assert out["mane_p_hgvs"] == "NP_001035957.1:p.(Val1392Met)"       # 1371 + 21
    assert out["genomic_hgvs"] == "NC_000017.11:g.31258344G>A"
    assert f.asked == ["NM_000267.3:c.4111G>A", "NC_000017.11:g.31258344G>A"]


def test_an_accession_in_the_text_is_used_as_written():
    f = fake(MANE_DIRECT)
    assert vn.normalize("NM_001042492.3:c.2970_2972del", "not stated", f, TODAY)["mane_c_hgvs"].endswith("c.2970_2972del")
    assert f.asked == ["NM_001042492.3:c.2970_2972del"]


@pytest.mark.parametrize("reference", ["not stated", "Not Stated", "", None])
def test_a_bare_c_position_with_no_stated_reference_is_refused_and_nothing_is_asked(reference):
    f = fake({})
    with pytest.raises(vn.CannotNormalize, match="no reference sequence"):
        vn.normalize("c.4111G>A", reference, f, TODAY)
    assert f.asked == []                                                # the reference is never filled in


@pytest.mark.parametrize("text, reference, why", [
    ("", "NM_000267.3", "empty"),
    ("c.1del", "NM_000267", "not a RefSeq accession with a version"),
    ("c.1del", "the NF1 cDNA", "not a RefSeq accession with a version"),
    ("XX_1.1:c.1del", "not stated", "not a RefSeq accession with a version"),
    ("NP_001035957.1:p.Met992del", "not stated", "protein-level"),
    ("p.Met992del", "NP_001035957.1", "protein-level"),
])
def test_other_inputs_are_refused_before_any_request(text, reference, why):
    f = fake({})
    with pytest.raises(vn.CannotNormalize, match=why):
        vn.normalize(text, reference, f, TODAY)
    assert f.asked == []


def test_a_reference_mismatch_is_reported_with_the_tools_warning():
    f = fake({"NM_000267.3:c.4111A>G": recorded("variantvalidator_nm_000267_3_c_4111GtoA.json") | {"flag": "warning"}})
    with pytest.raises(vn.CannotNormalize, match="VariantValidator cannot map"):
        vn.normalize("c.4111A>G", "NM_000267.3", f, TODAY)


def test_a_position_outside_the_transcript_is_refused_with_the_tools_reason():
    f = fake({"NM_001042492.3:c.99999999del": recorded("variantvalidator_out_of_range.json")})
    with pytest.raises(vn.CannotNormalize, match="outside the bounds of the reference sequence"):
        vn.normalize("c.99999999del", "NM_001042492.3", f, TODAY)


def test_a_variant_in_another_gene_is_refused():
    other = json.loads(json.dumps(MANE_DIRECT["NM_001042492.3:c.2970_2972del"]))
    other["NM_001042492.3:c.2970_2972del"]["gene_symbol"] = "TP53"
    with pytest.raises(vn.CannotNormalize, match="not NF1"):
        vn.normalize("c.2970_2972del", "NM_001042492.3", fake({"NM_001042492.3:c.2970_2972del": other}), TODAY)


def test_an_answer_without_a_version_or_a_flag_is_cannot_run_not_ok():
    no_version = json.loads(json.dumps(MANE_DIRECT["NM_001042492.3:c.2970_2972del"]))
    no_version["metadata"] = {}
    with pytest.raises(vn.CannotRun):
        vn.normalize("c.2970_2972del", "NM_001042492.3", fake({"NM_001042492.3:c.2970_2972del": no_version}), TODAY)
    with pytest.raises(vn.CannotRun):
        vn.normalize("c.2970_2972del", "NM_001042492.3", lambda url: {"nope": 1}, TODAY)


def test_the_variant_object_keeps_the_papers_text_and_reference_and_adds_the_rest():
    f = fake(OLD_TRANSCRIPT)
    obj = vn.normalize_variant_object({"text": "c.4111G>A", "reference_sequence": "NM_000267.3"}, f, TODAY)
    assert obj["text"] == "c.4111G>A" and obj["reference_sequence"] == "NM_000267.3"
    assert {"genomic_hgvs", "mane_c_hgvs", "mane_p_hgvs", "tool", "tool_version", "normalized_date"} <= set(obj)


def test_the_variant_object_validates_against_the_claim_schema():
    import jsonschema
    schema = json.loads((ROOT / "claims" / "schema.json").read_text())["properties"]["variant"]
    obj = vn.normalize_variant_object({"text": "c.4111G>A", "reference_sequence": "NM_000267.3"}, fake(OLD_TRANSCRIPT), TODAY)
    jsonschema.validate(obj, schema)


def test_the_cli_prints_the_object_and_exits_by_outcome(capsys):
    assert vn.main(["--text", "c.4111G>A", "--reference", "NM_000267.3"], fetch=fake(OLD_TRANSCRIPT)) == 0
    assert json.loads(capsys.readouterr().out)["mane_c_hgvs"] == "NM_001042492.3:c.4174G>A"
    assert vn.main(["--text", "c.4111G>A"], fetch=fake({})) == 1
    assert "CANNOT NORMALIZE" in capsys.readouterr().err

    def boom(url):
        raise vn.CannotRun("URLError: no network")
    assert vn.main(["--text", "c.1del", "--reference", "NM_000267.3"], fetch=boom) == 2


def test_the_cli_reads_a_claim_file(tmp_path, capsys):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"variant": {"text": "c.4111G>A", "reference_sequence": "NM_000267.3"}}))
    assert vn.main(["--claim", str(p)], fetch=fake(OLD_TRANSCRIPT)) == 0
    assert p.read_text() == json.dumps({"variant": {"text": "c.4111G>A", "reference_sequence": "NM_000267.3"}})   # never written
