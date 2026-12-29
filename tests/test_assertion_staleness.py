"""Offline unit and CLI tests for scripts/check_assertion_staleness.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import check_assertion_staleness as cas  # noqa: E402


def _git_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "GIT_AUTHOR_NAME": "Emily (nf1-swarm)",
        "GIT_AUTHOR_EMAIL": "emily@nf1-swarm.bot",
        "GIT_COMMITTER_NAME": "Emily (nf1-swarm)",
        "GIT_COMMITTER_EMAIL": "emily@nf1-swarm.bot",
    }


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def test_collect_assertion_specific_curies_sources_and_nf1_exclusion(tmp_path):
    claims_dir = tmp_path / "claims" / "accepted"
    _write_json(
        claims_dir / "C0010.json",
        {
            "claim_id": "C0010",
            "source_pmid": "PMID:31000001",
            "related_nodes": [
                {"identifier": "MONDO:0018975"},
                {"identifier": "NCBIGene:4763"},
                {"identifier": "CHEBI:75998"},
                {"identifier": "MONDO:0016686"},
            ],
        },
    )

    # 1. Backlog target_entities + derivation.question_curies exclude generic NF1 CURIEs
    assertion = {
        "assertion_id": "A0001",
        "derivation": {
            "question_curies": ["MONDO:0018975", "CHEBI:90227"],
        },
    }
    backlog_row = {
        "question_id": "Q_11111111",
        "assertion_id": "A0001",
        "target_entities": [
            {"name": "NF1", "curie": "NCBIGene:4763", "label": "Gene"},
            {"name": "plexiform neurofibroma", "curie": "MONDO:0003304", "label": "Disease"},
            {"name": "ungrounded concept", "curie": None, "label": None},
        ],
    }
    curies = cas.collect_assertion_specific_curies(
        assertion,
        backlog_row=backlog_row,
        claims_dir=claims_dir,
    )
    assert curies == frozenset({"CHEBI:90227", "MONDO:0003304"})

    # 2. Fallback to related_nodes of based_on_claims / evidence when only generic NF1 in question
    fallback_assertion = {
        "assertion_id": "A0002",
        "derivation": {"question_curies": ["MONDO:0018975"]},
        "based_on_claims": ["C0010"],
    }
    fb_curies = cas.collect_assertion_specific_curies(
        fallback_assertion,
        backlog_row=None,
        claims_dir=claims_dir,
    )
    assert fb_curies == frozenset({"CHEBI:75998", "MONDO:0016686"})

    # 3. Fallback also supports `evidence` dicts
    evidence_assertion = {
        "assertion_id": "A0003",
        "evidence": [{"claim_id": "C0010"}],
    }
    ev_curies = cas.collect_assertion_specific_curies(
        evidence_assertion,
        backlog_row=None,
        claims_dir=claims_dir,
    )
    assert ev_curies == frozenset({"CHEBI:75998", "MONDO:0016686"})


def test_git_diff_staleness_detection_layouts_caching_and_cli_flags(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")

    # Initial corpus commit (commit 1): base claim C0001
    _write_json(
        repo / "claims" / "accepted" / "C0001.json",
        {
            "claim_id": "C0001",
            "source_pmid": "PMID:30000001",
            "semantic_triple": {"subject_id": "CHEBI:75998", "object_id": "MONDO:0016686"},
            "related_nodes": [{"identifier": "MONDO:0018975"}],
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "seed base claim")
    commit1 = _git(repo, "rev-parse", "HEAD")

    # Backlog linking A0001 (reverse link by assertion_id) and A0002 (direct question_id on assertion)
    backlog_lines = [
        json.dumps(
            {
                "question_id": "Q_aaaa1111",
                "assertion_id": "A0001",
                "question": "Does selumetinib shrink plexiform neurofibromas in NF1?",
                "status": "ready",
                "target_entities": [
                    {"name": "NF1", "curie": "MONDO:0018975", "label": "Disease"},
                    {"name": "selumetinib", "curie": "CHEBI:90227", "label": "Drug"},
                    {"name": "plexiform neurofibroma", "curie": "MONDO:0003304", "label": "Disease"},
                ],
            }
        ),
        json.dumps(
            {
                "question_id": "Q_bbbb2222",
                "question": "Does trametinib preserve visual acuity in NF1 OPG?",
                "status": "ready",
                "target_entities": [
                    {"name": "NF1", "curie": "NCBIGene:4763", "label": "Gene"},
                    {"name": "trametinib", "curie": "CHEBI:75998", "label": "Drug"},
                    {"name": "optic pathway glioma", "curie": "MONDO:0016686", "label": "Disease"},
                ],
            }
        ),
    ]
    (repo / "questions").mkdir(parents=True, exist_ok=True)
    (repo / "questions" / "backlog.jsonl").write_text("\n".join(backlog_lines) + "\n", encoding="utf-8")

    # Accepted Assertions in BOTH <verdict>/A####.json layout AND flat assertions/accepted/A####.json layout
    # A0001: insufficient, linked via backlog assertion_id, 2 specific CURIEs (CHEBI:90227, MONDO:0003304)
    _write_json(
        repo / "assertions" / "accepted" / "insufficient" / "A0001.json",
        {
            "assertion_id": "A0001",
            "verdict": "insufficient",
            "question": "Does selumetinib shrink plexiform neurofibromas in NF1?",
            "derivation": {"corpus_commit": commit1},
        },
    )
    # A0002: supported, flat single-directory layout, explicit question_id, same corpus_commit=commit1
    _write_json(
        repo / "assertions" / "accepted" / "A0002.json",
        {
            "assertion_id": "A0002",
            "verdict": "supported",
            "question_id": "Q_bbbb2222",
            "question": "Does trametinib preserve visual acuity in NF1 OPG?",
            "corpus_commit": commit1,
        },
    )
    # A0003: insufficient, fallback to based_on_claims (C0001 -> CHEBI:75998 + MONDO:0016686)
    _write_json(
        repo / "assertions" / "accepted" / "insufficient" / "A0003.json",
        {
            "assertion_id": "A0003",
            "verdict": "insufficient",
            "question": "Fallback claim-CURIE assertion for trametinib in OPG?",
            "based_on_claims": ["C0001"],
            "derivation": {"corpus_commit": commit1},
        },
    )
    # A0004: only generic NF1 CURIEs -> must NOT match generic NF1 claims
    _write_json(
        repo / "assertions" / "accepted" / "insufficient" / "A0004.json",
        {
            "assertion_id": "A0004",
            "verdict": "insufficient",
            "question": "Generic NF1-only question?",
            "derivation": {
                "corpus_commit": commit1,
                "question_curies": ["MONDO:0018975", "NCBIGene:4763"],
            },
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add accepted assertions")

    # Commit 3: newly accepted claims after commit1
    # C0002 & C0003 match A0001 (same PMID:40000001 -> 1 PMID, 2 claims)
    _write_json(
        repo / "claims" / "accepted" / "C0002.json",
        {
            "claim_id": "C0002",
            "source_pmid": "PMID:40000001",
            "semantic_triple": {"subject_id": "CHEBI:90227", "object_id": "MONDO:0003304"},
        },
    )
    _write_json(
        repo / "claims" / "accepted" / "C0003.json",
        {
            "claim_id": "C0003",
            "source_pmid": "40000001",
            "related_nodes": [{"identifier": "CHEBI:90227"}, {"identifier": "MONDO:0003304"}],
        },
    )
    # C0004 matches A0001 from a 2nd PMID (PMID:40000002 -> total for A0001: 2 PMIDs, 3 claims)
    _write_json(
        repo / "claims" / "accepted" / "C0004.json",
        {
            "claim_id": "C0004",
            "source_pmid": "PMID:40000002",
            "related_nodes": [{"identifier": "CHEBI:90227"}, {"identifier": "MONDO:0003304"}],
        },
    )
    # C0005 matches A0002 & A0003 (1 PMID:40000003, 1 claim)
    _write_json(
        repo / "claims" / "accepted" / "C0005.json",
        {
            "claim_id": "C0005",
            "source_pmid": "PMID:40000003",
            "semantic_triple": {"subject_id": "CHEBI:75998", "object_id": "MONDO:0016686"},
        },
    )
    # C0006 has only generic NF1 CURIEs + 1 of A0001's CURIEs -> should NOT match A0001 (needs >=2) or A0004
    _write_json(
        repo / "claims" / "accepted" / "C0006.json",
        {
            "claim_id": "C0006",
            "source_pmid": "PMID:40000004",
            "related_nodes": [
                {"identifier": "MONDO:0018975"},
                {"identifier": "NCBIGene:4763"},
                {"identifier": "CHEBI:90227"},
            ],
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add new accepted claims")

    # Verify per-commit git diff caching: 4 assertions sharing commit1 -> only 1 git diff call!
    with mock.patch.object(cas, "_git_added_claim_paths", wraps=cas._git_added_claim_paths) as spy:
        report = cas.check_assertion_staleness(repo_root=repo, min_new_pmids=1)
        assert spy.call_count == 1

    assert report["assertions_scanned"] == 4
    assert report["unique_corpus_commits"] == 1
    assert report["stale_count"] == 3
    ids = [r["assertion_id"] for r in report["results"]]
    assert ids == ["A0001", "A0002", "A0003"]

    a1 = report["results"][0]
    assert a1["question_id"] == "Q_aaaa1111"
    assert a1["new_pmid_count"] == 2
    assert a1["new_claim_count"] == 3
    assert a1["new_pmids"] == ["PMID:40000001", "PMID:40000002"]
    assert a1["new_claim_ids"] == ["C0002", "C0003", "C0004"]

    a2 = report["results"][1]
    assert a2["question_id"] == "Q_bbbb2222"
    assert a2["verdict"] == "supported"
    assert a2["new_pmid_count"] == 1
    assert a2["new_claim_ids"] == ["C0005"]

    a3 = report["results"][2]
    assert a3["new_pmid_count"] == 1
    assert a3["new_claim_ids"] == ["C0005"]

    # CLI test: --json, --verdict, --min-new-pmids, --limit
    proc_json = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "check_assertion_staleness.py"),
            "--repo-root",
            str(repo),
            "--verdict",
            "insufficient",
            "--min-new-pmids",
            "2",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out_json = json.loads(proc_json.stdout)
    assert [r["assertion_id"] for r in out_json["results"]] == ["A0001"]

    # CLI test: default table output with --limit 1
    proc_table = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "check_assertion_staleness.py"),
            "--repo-root",
            str(repo),
            "--limit",
            "1",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Assertion Staleness Report: 3 stale / 4 scanned" in proc_table.stdout
    assert "A0001" in proc_table.stdout
    assert "A0002" not in proc_table.stdout
