"""Tests for literature/plots.py (papers-by-year CDF figure generation)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "literature"))
import plots as lp  # noqa: E402


def test_load_processed_papers_deduplicates_and_tracks_accepted(tmp_path: Path):
    for folder in ("accepted", "pending", "rejected"):
        (tmp_path / "claims" / folder).mkdir(parents=True)
    (tmp_path / "literature").mkdir()

    (tmp_path / "claims" / "accepted" / "C0001.json").write_text(
        json.dumps({"source_pmid": "PMID:1", "source_date": "1990-07-01"}), encoding="utf-8"
    )
    (tmp_path / "claims" / "accepted" / "C0002.json").write_text(
        json.dumps({"source_pmid": "PMID:1", "source_date": "1990-07-01"}), encoding="utf-8"
    )
    (tmp_path / "claims" / "pending" / "pending_a.json").write_text(
        json.dumps({"source_pmid": "PMID:2", "source_date": "1938-05-01"}), encoding="utf-8"
    )
    (tmp_path / "claims" / "rejected" / "R0001.json").write_text(
        json.dumps({"source_doi": "10.1/x", "source_date": "2020-04-01"}), encoding="utf-8"
    )

    (tmp_path / "literature" / "processed.md").write_text(
        "| Paper | PMID | Claims | Date | IDs |\n"
        "|---|---|---|---|---|\n"
        "| Klaber 1938 (Proc R Soc Med) | 2 | 5 | 2026-12-11 | x |\n"
        "| Xu et al. 1990 (Cell) | 1 | 6 | 2026-12-11 | y |\n",
        encoding="utf-8",
    )

    papers = lp.load_processed_papers(tmp_path)
    assert len(papers) == 3
    assert [p["year"] for p in papers] == [1938, 1990, 2020]
    by_key = {p["key"]: p for p in papers}
    assert by_key["PMID:1"]["has_accepted"] is True
    assert by_key["PMID:1"]["claim_count"] == 2
    assert by_key["PMID:1"]["author"] == "Xu et al."
    assert by_key["PMID:2"]["has_accepted"] is False
    assert by_key["PMID:2"]["author"] == "Klaber"
    assert by_key["10.1/x"]["has_accepted"] is False


def test_plot_papers_by_year_cdf_writes_valid_png(tmp_path: Path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("numpy")
    papers = [
        {"key": "PMID:1", "year": 1938, "has_accepted": True},
        {"key": "PMID:2", "year": 1990, "has_accepted": True},
        {"key": "PMID:3", "year": 2008, "has_accepted": True},
        {"key": "PMID:4", "year": 2020, "has_accepted": False},
    ]
    out_png = tmp_path / "cdf.png"
    summary = lp.plot_papers_by_year_cdf(papers, output_path=out_png)

    assert out_png.is_file()
    assert out_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert summary["total_papers"] == 4
    assert summary["accepted_papers"] == 3
    assert summary["oldest_year"] == 1938
    assert summary["newest_year"] == 2020
    assert summary["span_years"] == 82


def test_resolve_paper_access_uses_cache_and_fallback(tmp_path: Path):
    cache = tmp_path / "paper_access.csv"
    cache.write_text("pmid,access_status,pmcid\n1,open_access,PMC123\n2,paywalled,\n", encoding="utf-8")
    papers = [
        {"key": "PMID:1", "bare_pmid": "1", "year": 2010, "notes_has_pmc": False},
        {"key": "PMID:2", "bare_pmid": "2", "year": 1990, "notes_has_pmc": False},
        {"key": "PMID:3", "bare_pmid": "3", "year": 2015, "notes_has_pmc": True},
        {"key": "PMID:4", "bare_pmid": "4", "year": 1988, "notes_has_pmc": False},
    ]
    resolved = lp.resolve_paper_access(papers, cache_path=cache, fetch_missing=False)
    by_k = {p["key"]: p["access_status"] for p in resolved}
    assert by_k == {
        "PMID:1": "open_access",
        "PMID:2": "paywalled",
        "PMID:3": "open_access",
        "PMID:4": "paywalled",
    }


def test_plot_access_by_year_stacked_writes_valid_png(tmp_path: Path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("numpy")
    papers = [
        {"key": "PMID:1", "year": 1938, "access_status": "open_access"},
        {"key": "PMID:2", "year": 1991, "access_status": "paywalled"},
        {"key": "PMID:3", "year": 2009, "access_status": "open_access"},
        {"key": "PMID:4", "year": 2012, "access_status": "open_access"},
    ]
    out_png = tmp_path / "access_stacked.png"
    summary = lp.plot_access_by_year_stacked(papers, output_path=out_png)
    assert out_png.is_file()
    assert out_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert summary["total_papers"] == 4
    assert summary["open_access_papers"] == 3
    assert summary["paywalled_papers"] == 1


def test_resolve_paper_fields_uses_cache_and_fallback(tmp_path: Path):
    cache = tmp_path / "paper_fields.csv"
    cache.write_text(
        "pmid,icite_domain,openalex_field,openalex_subfield\n"
        "1,Human / Clinical,Medicine,Clinical Neurology\n"
        "2,Molecular / Cellular,Biochemistry,Molecular Biology\n",
        encoding="utf-8",
    )
    papers = [
        {"key": "PMID:1", "bare_pmid": "1", "year": 2005},
        {"key": "PMID:2", "bare_pmid": "2", "year": 1995},
        {"key": "PMID:3", "bare_pmid": "3", "year": 2015},
    ]
    resolved = lp.resolve_paper_fields(papers, cache_path=cache, fetch_missing=False)
    by_k = {p["key"]: (p["icite_domain"], p["openalex_subfield"]) for p in resolved}
    assert by_k == {
        "PMID:1": ("Human / Clinical", "Clinical Neurology"),
        "PMID:2": ("Molecular / Cellular", "Molecular Biology"),
        "PMID:3": ("Unclassified", "Unclassified"),
    }


def test_plot_fields_cdf_writes_valid_png(tmp_path: Path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("numpy")
    papers = [
        {"key": "PMID:1", "year": 1938, "icite_domain": "Human / Clinical", "openalex_subfield": "Clinical Neurology"},
        {"key": "PMID:2", "year": 1990, "icite_domain": "Molecular / Cellular", "openalex_subfield": "Molecular Biology"},
        {"key": "PMID:3", "year": 2005, "icite_domain": "Animal Model", "openalex_subfield": "Oncology"},
        {"key": "PMID:4", "year": 2015, "icite_domain": "Human / Clinical", "openalex_subfield": "Ophthalmology"},
    ]
    out_png = tmp_path / "fields_cdf.png"
    summary = lp.plot_fields_cdf(papers, output_path=out_png)
    assert out_png.is_file()
    assert out_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert summary["total_papers"] == 4
    assert summary["icite_totals"]["Human / Clinical"] == 2


def test_load_processed_papers_and_resolve_access_recognizes_unpaywall_and_europe_pmc(tmp_path: Path):
    for folder in ("accepted", "pending", "rejected"):
        (tmp_path / "claims" / folder).mkdir(parents=True)
    (tmp_path / "literature").mkdir()

    (tmp_path / "claims" / "accepted" / "C0001.json").write_text(
        json.dumps(
            {
                "source_pmid": "PMID:5001",
                "source_date": "2024-03-01",
                "notes": "Full text fetched via unpaywall_pdf (MDPI Gold OA).",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "claims" / "accepted" / "C0002.json").write_text(
        json.dumps(
            {
                "source_pmid": "PMID:5002",
                "source_date": "2023-06-01",
                "notes": "Extracted from europe_pmc_xml fullTextXML.",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "claims" / "accepted" / "C0003.json").write_text(
        json.dumps(
            {
                "source_pmid": "PMID:5003",
                "source_date": "1995-01-01",
                "notes": "Extracted from local paywalled PDF.",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "literature" / "processed.md").write_text("", encoding="utf-8")

    papers = lp.load_processed_papers(tmp_path)
    by_k = {p["key"]: p for p in papers}
    assert by_k["PMID:5001"]["notes_has_oa_source"] is True
    assert by_k["PMID:5002"]["notes_has_oa_source"] is True
    assert by_k["PMID:5003"]["notes_has_oa_source"] is False

    # Even if previously cached as paywalled, Unpaywall / Europe PMC notes upgrade to open_access
    cache = tmp_path / "paper_access.csv"
    cache.write_text(
        "pmid,access_status,pmcid\n5001,paywalled,\n5002,paywalled,\n5003,paywalled,\n",
        encoding="utf-8",
    )
    resolved = lp.resolve_paper_access(papers, cache_path=cache, fetch_missing=False)
    statuses = {p["key"]: p["access_status"] for p in resolved}
    assert statuses == {
        "PMID:5001": "open_access",
        "PMID:5002": "open_access",
        "PMID:5003": "paywalled",
    }
    cache_text = cache.read_text(encoding="utf-8")
    assert "5001,open_access," in cache_text
    assert "5002,open_access," in cache_text
    assert "5003,paywalled," in cache_text
