import json

import pytest

import run_benchmark as bench


def test_pending_not_scored(tmp_path):
    assert bench.load_cases(tmp_path, "approved") == []
    (tmp_path / "approved").mkdir()
    (tmp_path / "approved/001.json").write_text('{}')
    with pytest.raises(ValueError):
        bench.load_cases(tmp_path, "approved")


def test_rank_and_integrity():
    case = bench.Case(id="NF1-001", category="trial", question="Responders?",
                      tool="search_claims", query="response", claim_id="C1",
                      pmid="PMID:1", quote="exact", as_of_year=2020)
    row = dict(claim_id="C1", source_pmid="PMID:1", source_quote="exact", source_date="2020")
    rows = [dict(row, claim_id="C2"), row]
    result = bench.score(case, {"claims": rows})
    assert result["rank"] == 2 and not result["errors"]
    rows[0]["source_date"] = "2021"
    row.update(source_pmid="PMID:2", source_quote="changed")
    assert set(bench.score(case, {"claims": rows})["errors"]) == {"date", "citation", "quote"}
    assert "missing" in bench.score(case, {"claims": []})["errors"]


def test_entity_top_one():
    case = bench.Case(id="NF1-002", category="alias", question="Alias?",
                      tool="resolve_entity", query="OPG", curie="MONDO:1")
    assert bench.score(case, {"matches": [{"curie": "MONDO:1"}]})["errors"] == []
    assert bench.score(case, {"matches": []})["errors"]


def test_no_approved_is_not_a_pass():
    assert bench.summary([]) == {"status": "NOT SCORED", "count": 0}
    rows = [dict(tool="search_claims", rank=2, errors=[], ms=1),
            dict(tool="search_claims", rank=None, errors=["missing"], ms=3)]
    stats = bench.summary(rows)
    assert stats["recall@10"] == 0.5 and stats["mrr@10"] == 0.25
    assert stats["status"] == "FAIL"


def test_review_required(tmp_path):
    folder = tmp_path / "approved"
    folder.mkdir()
    case: dict = dict(id="NF1-001", category="alias", question="Alias?",
                tool="resolve_entity", query="OPG", curie="MONDO:1")
    path = folder / "NF1-001.json"
    path.write_text(json.dumps(case))
    with pytest.raises(ValueError):
        bench.load_cases(tmp_path, "approved")
    case["review"] = dict(reviewer="test", reviewed_at="2025-01-01", source="fixture")
    path.write_text(json.dumps(case))
    assert len(bench.load_cases(tmp_path, "approved")) == 1


def test_cli_empty(tmp_path):
    assert bench.main([], tmp_path, tmp_path) == 0
    assert "NOT SCORED" in (tmp_path / "summary.md").read_text()
