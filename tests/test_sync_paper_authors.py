"""Offline unit tests for scripts/sync_paper_authors.py and sync-authors workflow."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import sync_paper_authors as spa  # noqa: E402


SAMPLE_OPENALEX_WORK = {
    "id": "https://openalex.org/W2100000001",
    "doi": "https://doi.org/10.1016/j.cell.1990.07.001",
    "ids": {
        "openalex": "https://openalex.org/W2100000001",
        "doi": "https://doi.org/10.1016/j.cell.1990.07.001",
        "pmid": "https://pubmed.ncbi.nlm.nih.gov/2116237",
    },
    "publication_year": 1990,
    "authorships": [
        {
            "author_position": "first",
            "is_corresponding": True,
            "raw_author_name": "G. F. Xu",
            "author": {
                "id": "https://openalex.org/A5000000001",
                "display_name": "Gangfeng Xu",
                "orcid": "https://orcid.org/0000-0001-2345-678x",
            },
            "institutions": [
                {
                    "id": "https://openalex.org/I223532165",
                    "display_name": "University of Utah",
                    "ror": "https://ror.org/03r0ha626",
                    "country_code": "US",
                }
            ],
        },
        {
            "author_position": "middle",
            "is_corresponding": False,
            "raw_author_name": "P. O'Connell",
            "author": {
                "id": "https://openalex.org/A5000000002",
                "display_name": "Peter O'Connell",
                "orcid": None,
            },
            "institutions": [
                {
                    "id": "https://openalex.org/I999999999",
                    "display_name": "Legacy Genetics Lab",
                    "ror": None,
                    "country_code": "US",
                }
            ],
        },
        {
            "author_position": "last",
            "is_corresponding": False,
            "raw_author_name": "R. White",
            "author": {
                "id": None,
                "display_name": "Raymond White",
                "orcid": None,
            },
            "institutions": [],
        },
    ],
}


def test_parse_openalex_work_canonical_ids_and_normalized_institutions() -> None:
    pmid_key, paper_entry, author_records, inst_records = spa.parse_openalex_work(
        SAMPLE_OPENALEX_WORK
    )

    assert pmid_key == "PMID:2116237"
    assert paper_entry is not None
    assert paper_entry["pmid"] == "PMID:2116237"
    assert paper_entry["openalex_work_id"] == "W2100000001"
    assert paper_entry["doi"] == "10.1016/j.cell.1990.07.001"
    assert paper_entry["year"] == 1990
    assert paper_entry["source"] == "openalex"

    authors = paper_entry["authors"]
    assert len(authors) == 3

    # First author: ORCID canonical ID + ROR URL institution_id
    assert authors[0]["author_id"] == "ORCID:0000-0001-2345-678X"
    assert authors[0]["order"] == 1
    assert authors[0]["position"] == "first"
    assert authors[0]["is_corresponding"] is True
    assert authors[0]["institution_ids"] == ["https://ror.org/03r0ha626"]

    # Second author: OpenAlex-only canonical ID + OpenAlex institution ID fallback (no ROR)
    assert authors[1]["author_id"] == "OA:A5000000002"
    assert authors[1]["order"] == 2
    assert authors[1]["position"] == "middle"
    assert authors[1]["is_corresponding"] is False
    assert authors[1]["institution_ids"] == ["I999999999"]

    # Third author: PubMed fallback canonical ID
    assert authors[2]["author_id"] == "PM:raymond_white"
    assert authors[2]["order"] == 3
    assert authors[2]["position"] == "last"
    assert authors[2]["institution_ids"] == []

    # Normalized institutions table
    assert inst_records["https://ror.org/03r0ha626"] == {
        "id": "https://ror.org/03r0ha626",
        "name": "University of Utah",
        "country": "US",
    }
    assert inst_records["I999999999"] == {
        "id": "I999999999",
        "name": "Legacy Genetics Lab",
        "country": "US",
    }

    # Author records omit null optional fields
    xu = author_records["ORCID:0000-0001-2345-678X"]
    assert xu["author_id"] == "ORCID:0000-0001-2345-678X"
    assert xu["display_name"] == "Gangfeng Xu"
    assert xu["orcid"] == "0000-0001-2345-678X"
    assert xu["openalex_id"] == "A5000000001"
    assert xu["confidence"] == "orcid"
    assert xu["aliases"] == ["G. F. Xu", "Gangfeng Xu"]
    assert xu["affiliation_ids"] == ["https://ror.org/03r0ha626"]

    oconnell = author_records["OA:A5000000002"]
    assert "orcid" not in oconnell
    assert oconnell["openalex_id"] == "A5000000002"
    assert oconnell["confidence"] == "openalex"

    white = author_records["PM:raymond_white"]
    assert "orcid" not in white
    assert "openalex_id" not in white
    assert "affiliation_ids" not in white
    assert white["confidence"] == "pubmed_unverified"


def test_apply_overrides_merge_rename_and_opt_out() -> None:
    paper_authors = {
        "PMID:100": {
            "pmid": "PMID:100",
            "openalex_work_id": "W1",
            "year": 2020,
            "source": "openalex",
            "authors": [
                {
                    "author_id": "OA:A1",
                    "order": 1,
                    "position": "first",
                    "is_corresponding": True,
                    "institution_ids": ["https://ror.org/01abc"],
                },
                {
                    "author_id": "ORCID:0000-0002-0000-0002",
                    "order": 2,
                    "position": "last",
                    "is_corresponding": False,
                    "institution_ids": [],
                },
            ],
        },
        "PMID:200": {
            "pmid": "PMID:200",
            "openalex_work_id": "W2",
            "year": 2021,
            "source": "openalex",
            "authors": [
                {
                    "author_id": "ORCID:0000-0001-0000-0001",
                    "order": 1,
                    "position": "first",
                    "is_corresponding": True,
                    "institution_ids": ["https://ror.org/01abc"],
                },
            ],
        },
    }
    authors = {
        "OA:A1": {
            "author_id": "OA:A1",
            "display_name": "J. Doe",
            "openalex_id": "A1",
            "aliases": ["J. Doe"],
            "affiliation_ids": ["https://ror.org/01abc"],
            "confidence": "openalex",
        },
        "ORCID:0000-0001-0000-0001": {
            "author_id": "ORCID:0000-0001-0000-0001",
            "display_name": "Jane Doe",
            "orcid": "0000-0001-0000-0001",
            "openalex_id": "A2",
            "aliases": ["Jane Doe"],
            "affiliation_ids": ["https://ror.org/01abc"],
            "confidence": "orcid",
        },
        "ORCID:0000-0002-0000-0002": {
            "author_id": "ORCID:0000-0002-0000-0002",
            "display_name": "Private Researcher",
            "orcid": "0000-0002-0000-0002",
            "openalex_id": "A3",
            "aliases": ["Private Researcher"],
            "confidence": "orcid",
        },
    }
    overrides = {
        "merge": {"OA:A1": "ORCID:0000-0001-0000-0001"},
        "rename": {"ORCID:0000-0001-0000-0001": "Jane A. Doe"},
        "opt_out": ["ORCID:0000-0002-0000-0002"],
    }

    updated_papers, updated_authors = spa.apply_overrides(paper_authors, authors, overrides)

    assert "OA:A1" not in updated_authors
    assert updated_papers["PMID:100"]["authors"][0]["author_id"] == "ORCID:0000-0001-0000-0001"

    jane = updated_authors["ORCID:0000-0001-0000-0001"]
    assert jane["display_name"] == "Jane A. Doe"
    assert jane["confidence"] == "orcid"
    assert set(jane["aliases"]) == {"J. Doe", "Jane Doe", "Jane A. Doe"}

    assert updated_authors["ORCID:0000-0002-0000-0002"].get("opt_out") is True


def test_jsonl_roundtrip_and_metrics_join(tmp_path: Path) -> None:
    claims_dir = tmp_path / "claims" / "accepted"
    claims_dir.mkdir(parents=True)
    (claims_dir / "C0001.json").write_text(
        json.dumps({"claim_id": "C0001", "source_pmid": "PMID:100"}), encoding="utf-8"
    )
    (claims_dir / "C0002.json").write_text(
        json.dumps({"claim_id": "C0002", "source_pmid": "PMID:100"}), encoding="utf-8"
    )
    (claims_dir / "C0003.json").write_text(
        json.dumps({"claim_id": "C0003", "source_pmid": "PMID:200"}), encoding="utf-8"
    )
    (claims_dir / "C0004.json").write_text(
        json.dumps({"claim_id": "C0004", "source_pmid": "PMID:300"}), encoding="utf-8"
    )

    assertions_dir = tmp_path / "assertions" / "accepted" / "supported"
    assertions_dir.mkdir(parents=True)
    (assertions_dir / "A0001.json").write_text(
        json.dumps(
            {
                "assertion_id": "A0001",
                "argument": [
                    {"claim_id": "C0001", "role": "supports"},
                    {"claim_id": "C0002", "role": "supports"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (assertions_dir / "A0002.json").write_text(
        json.dumps(
            {
                "assertion_id": "A0002",
                "argument": [{"claim_id": "C0003", "role": "supports"}],
            }
        ),
        encoding="utf-8",
    )

    institutions = {
        "https://ror.org/02": {"id": "https://ror.org/02", "name": "Other Inst", "country": "US"},
        "https://ror.org/01": {"id": "https://ror.org/01", "name": "Way Lab", "country": "US"},
    }
    paper_authors = {
        "PMID:200": {
            "pmid": "PMID:200",
            "openalex_work_id": "W200",
            "year": 2021,
            "source": "openalex",
            "authors": [
                {
                    "author_id": "ORCID:0000-0001-0000-0001",
                    "order": 1,
                    "position": "first",
                    "is_corresponding": True,
                    "institution_ids": ["https://ror.org/01"],
                },
                {
                    "author_id": "ORCID:0000-0009-0000-0009",
                    "order": 2,
                    "position": "last",
                    "is_corresponding": False,
                    "institution_ids": [],
                },
            ],
        },
        "PMID:100": {
            "pmid": "PMID:100",
            "openalex_work_id": "W100",
            "year": 2020,
            "source": "openalex",
            "authors": [
                {
                    "author_id": "ORCID:0000-0001-0000-0001",
                    "order": 1,
                    "position": "first",
                    "is_corresponding": True,
                    "institution_ids": ["https://ror.org/01"],
                },
                {
                    "author_id": "OA:A2",
                    "order": 2,
                    "position": "last",
                    "is_corresponding": False,
                    "institution_ids": ["https://ror.org/02"],
                },
            ],
        },
    }
    authors = {
        "ORCID:0000-0009-0000-0009": {
            "author_id": "ORCID:0000-0009-0000-0009",
            "display_name": "Opted Out",
            "orcid": "0000-0009-0000-0009",
            "openalex_id": "A9",
            "aliases": ["Opted Out"],
            "confidence": "orcid",
            "opt_out": True,
        },
        "ORCID:0000-0001-0000-0001": {
            "author_id": "ORCID:0000-0001-0000-0001",
            "display_name": "Alice Smith",
            "orcid": "0000-0001-0000-0001",
            "openalex_id": "A1",
            "aliases": ["Alice Smith"],
            "affiliation_ids": ["https://ror.org/01"],
            "confidence": "orcid",
        },
        "OA:A2": {
            "author_id": "OA:A2",
            "display_name": "A. Smith",
            "openalex_id": "A2",
            "aliases": ["A. Smith"],
            "affiliation_ids": ["https://ror.org/02"],
            "confidence": "openalex",
        },
    }

    inst_path = tmp_path / "institutions.jsonl"
    auth_path = tmp_path / "authors.jsonl"
    pa_path = tmp_path / "paper_authors.jsonl"

    spa.write_sorted_jsonl(inst_path, institutions)
    spa.write_sorted_jsonl(auth_path, authors)
    spa.write_sorted_jsonl(pa_path, paper_authors)

    # Verify compact one-object-per-line sorted JSONL format
    inst_lines = inst_path.read_text(encoding="utf-8").splitlines()
    assert len(inst_lines) == 2
    assert json.loads(inst_lines[0])["id"] == "https://ror.org/01"
    assert ": " not in inst_lines[0]  # compact separators=(",", ":")

    pa_lines = pa_path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["pmid"] for line in pa_lines] == ["PMID:100", "PMID:200"]

    # Roundtrip via report_only sync
    metrics = spa.sync_paper_authors(
        claims_dir=claims_dir,
        assertions_dir=tmp_path / "assertions" / "accepted",
        paper_authors_path=pa_path,
        authors_path=auth_path,
        institutions_path=inst_path,
        overrides_path=tmp_path / "missing_overrides.yaml",
        report_only=True,
    )

    assert metrics["total_pmids"] == 3
    assert metrics["matched_pmids"] == 2
    assert metrics["missing_pmids"] == ["PMID:300"]
    assert metrics["unique_authors"] == 3
    assert metrics["unique_institutions"] == 2
    assert metrics["orcid_unique_authors"] == 2
    assert metrics["total_authorships"] == 4
    assert metrics["orcid_authorships"] == 3
    assert metrics["opted_out_count"] == 1

    assert len(metrics["top_25"]) == 2
    top1 = metrics["top_25"][0]
    assert top1["author_id"] == "ORCID:0000-0001-0000-0001"
    assert top1["papers"] == 2
    assert top1["first_author_papers"] == 2
    assert top1["last_author_papers"] == 0
    assert top1["claims"] == 3
    assert top1["assertions_informed"] == 2
    assert top1["primary_institution"] == "Way Lab"

    top2 = metrics["top_25"][1]
    assert top2["author_id"] == "OA:A2"
    assert top2["papers"] == 1
    assert top2["last_author_papers"] == 1
    assert top2["claims"] == 2
    assert top2["assertions_informed"] == 1
    assert top2["primary_institution"] == "Other Inst"

    assert len(metrics["potential_duplicates"]) == 1


def test_sync_authors_workflow_yaml_is_valid() -> None:
    wf_path = REPO_ROOT / ".github" / "workflows" / "sync-authors.yml"
    assert wf_path.exists()
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    # PyYAML 1.1 parses bare `on:` as boolean True
    triggers = data.get("on") or data.get(True)
    assert isinstance(triggers, dict)
    assert "workflow_dispatch" in triggers
    assert triggers["schedule"] == [{"cron": "30 3 * * 0"}]
    assert "sync-authors" in data.get("jobs", {})
