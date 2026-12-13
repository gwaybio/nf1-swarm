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
