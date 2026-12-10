"""Offline unit + real-git tests for scripts/claim_pipeline_queue.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import claim_pipeline_queue as cpq  # noqa: E402


def _make_fake_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "claims" / "pending").mkdir(parents=True)
    (root / "claims" / "accepted").mkdir(parents=True)
    (root / "claims" / "rejected").mkdir(parents=True)
    (root / "literature").mkdir(parents=True)
    (root / "claims" / "pending" / "pending_aaaaaaaa.json").write_text(
        json.dumps({"source_pmid": "PMID:11111111"}), encoding="utf-8"
    )
    (root / "claims" / "accepted" / "C0001.json").write_text(
        json.dumps({"source_pmid": "PMID:22222222"}), encoding="utf-8"
    )
    (root / "literature" / "processed.md").write_text(
        "# Processed Literature\n\n"
        "| Paper | PMID | Claims extracted | Date processed | Claim IDs |\n"
        "|-------|------|-----------------|----------------|-----------|\n"
        "| Sample 2020 | 33333333 | 4 | 2026-12-01 | pending_1 |\n",
        encoding="utf-8",
    )
    (root / "literature" / "queue.md").write_text(
        "- `[PENDING]` Queued paper — PMID:44444444\n", encoding="utf-8"
    )
    return root


def test_dedup_catches_all_four_sources_and_keeps_new(tmp_path):
    root = _make_fake_repo(tmp_path)
    issues = [
        {"number": 50, "state": "OPEN", "title": "[DIRK] Read: Foo — PMID:55555555 — OA", "body": ""},
        {"number": 51, "state": "CLOSED", "title": "[DIRK] Read: Bar", "body": "### PMID\n\n66666666\n"},
    ]
    res = cpq.dedup_pmids(
        ["PMID:11111111", "22222222", "33333333", "44444444", "55555555", "66666666", "77777777", "77777777"],
        repo_root=root,
        issues=issues,
    )
    assert res["checked"] == 7
    assert res["new"] == ["77777777"]
    by_pmid = {d["pmid"]: d["reasons"] for d in res["duplicates"]}
    assert any("in_claims" in r for r in by_pmid["11111111"])
    assert any("in_claims" in r for r in by_pmid["22222222"])
    assert "in_processed_md" in by_pmid["33333333"]
    assert "in_queue_md" in by_pmid["44444444"]
    assert any("#50(OPEN)" in r for r in by_pmid["55555555"])
    assert any("#51(CLOSED)" in r for r in by_pmid["66666666"])


def test_list_ready_filters_oa_processed_and_limits(tmp_path):
    root = _make_fake_repo(tmp_path)
    issues = [
        {"number": 10, "state": "OPEN", "title": "[DIRK] Read: Already extracted — PMID:22222222 — OA", "body": "PMC123", "labels": [{"name": "dirk"}]},
        {"number": 11, "state": "OPEN", "title": "[DIRK] Read: Paywalled — PMID:88888881 — PAYWALLED", "body": "**Full text status:** NOT READY", "labels": [{"name": "dirk"}]},
        {"number": 12, "state": "OPEN", "title": "[DIRK] Read: Ready OA — PMID:88888882 — OA", "body": "**Full text status:** READY — PMC999", "labels": [{"name": "dirk"}]},
        {"number": 13, "state": "OPEN", "title": "[DIRK] Read: Paywalled with ready label — PMID:88888883 — PAYWALLED", "body": "", "labels": [{"name": "dirk"}, {"name": "ready"}]},
        {"number": 14, "state": "OPEN", "title": "[DIRK] Read: Review OA — PMID:88888884 — OA", "body": "Paper type: review\nPMC888", "labels": [{"name": "dirk"}, {"name": "review"}]},
        {"number": 15, "state": "CLOSED", "title": "[DIRK] Read: Closed — PMID:88888885 — OA", "body": "PMC777", "labels": [{"name": "dirk"}]},
    ]
    oa_only = cpq.list_ready_issues(root, issues, limit=10, oa_only=True)
    assert [i["issue_number"] for i in oa_only] == [12, 13, 14]

    primary_only = cpq.list_ready_issues(root, issues, limit=10, oa_only=True, include_reviews=False)
    assert [i["issue_number"] for i in primary_only] == [12, 13]

    all_open = cpq.list_ready_issues(root, issues, limit=10, oa_only=False)
    assert [i["issue_number"] for i in all_open] == [11, 12, 13, 14]

    explicit = cpq.list_ready_issues(root, issues, limit=10, oa_only=False, only_issues={11, 12})
    assert [i["issue_number"] for i in explicit] == [11, 12]

    # Adding a local paywalled PDF makes #11 ready automatically (and prefers non-_dup file)
    pdf_dir = root / "literature" / "paywalled_pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    (pdf_dir / "PMID88888881_Author2020_dup.pdf").write_bytes(b"%PDF-1.4")
    (pdf_dir / "PMID88888881_Author2020.pdf").write_bytes(b"%PDF-1.4")
    with_pdf = cpq.list_ready_issues(root, issues, limit=10, oa_only=True)
    assert [i["issue_number"] for i in with_pdf] == [11, 12, 13, 14]
    item11 = next(i for i in with_pdf if i["issue_number"] == 11)
    assert item11["local_pdf"].endswith("PMID88888881_Author2020.pdf")


def test_queue_cited_dry_run_formats_without_at_tags_and_respects_caps(tmp_path):
    root = _make_fake_repo(tmp_path)
    fake_meta = {
        "90000001": {
            "pmid": "90000001",
            "title": "Primary NF1 cohort study.",
            "journal": "Br J Cancer",
            "year": "2020",
            "authors": ["Smith A", "Jones B", "Lee C"],
            "doi": "10.1038/example1",
            "pmcid": "PMC1234567",
        },
        "90000002": {
            "pmid": "90000002",
            "title": "Paywalled NF1 study.",
            "journal": "J Clin Oncol",
            "year": "2019",
            "authors": ["Doe J"],
            "doi": "10.1200/example2",
            "pmcid": None,
        },
    }
    title, body, tag = cpq.format_dirk_issue(fake_meta["90000001"], source_issue=40)
    assert tag == "OA"
    assert "@" not in title and "@" not in body
    assert "PMC1234567" in body and "issue #40" in body

    res = cpq.queue_cited_pmids(
        ["22222222", "90000001", "90000002"],
        repo_root=root,
        source_issue=40,
        max_new=10,
        oa_only=False,
        dry_run=True,
        issues=[],
        verifier=lambda p: fake_meta[p],
        sleep_seconds=0,
    )
    assert len(res["duplicates"]) == 1
    assert [c["pmid"] for c in res["created"]] == ["90000001", "90000002"]
    assert [c["access"] for c in res["created"]] == ["OA", "PAYWALLED"]

    oa_res = cpq.queue_cited_pmids(
        ["90000001", "90000002"],
        repo_root=root,
        oa_only=True,
        dry_run=True,
        issues=[],
        verifier=lambda p: fake_meta[p],
        sleep_seconds=0,
    )
    assert [c["pmid"] for c in oa_res["created"]] == ["90000001"]
    assert oa_res["skipped_non_oa"] == ["90000002"]


def test_record_processed_is_idempotent(tmp_path):
    p = tmp_path / "processed.md"
    first = cpq.record_processed(p, "Uusitalo 2017 (Br J Cancer)", "PMID:27931045", 5, ["pending_a", "pending_b"], "2026-12-10")
    assert first["updated"] is True
    second = cpq.record_processed(p, "Uusitalo 2017 (Br J Cancer)", "27931045", 5, ["pending_a"], "2026-12-10")
    assert second["updated"] is False and second["reason"] == "already_present"
    lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if "27931045" in ln]
    assert len(lines) == 1


def test_push_worktree_serializes_concurrent_dirk_worktrees_without_processed_md_conflict(tmp_path):
    origin = tmp_path / "origin.git"
    shared = tmp_path / "nf1-swarm"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(shared)], check=True)
    for k, v in (("user.name", "Test"), ("user.email", "test@example.com")):
        subprocess.run(["git", "-C", str(shared), "config", k, v], check=True)
    (shared / "literature").mkdir()
    (shared / "claims" / "pending").mkdir(parents=True)
    (shared / "literature" / "processed.md").write_text(
        "# Processed Literature\n\n"
        "| Paper | PMID | Claims extracted | Date processed | Claim IDs |\n"
        "|-------|------|-----------------|----------------|-----------|\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(shared), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(shared), "commit", "-q", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(shared), "push", "-q", "origin", "main"], check=True)

    wt1 = tmp_path / "wt-1"
    wt2 = tmp_path / "wt-2"
    subprocess.run(["git", "-C", str(shared), "worktree", "add", "--no-track", "-q", "-b", "dirk/p1", str(wt1), "origin/main"], check=True)
    subprocess.run(["git", "-C", str(shared), "worktree", "add", "--no-track", "-q", "-b", "dirk/p2", str(wt2), "origin/main"], check=True)

    # Both worktrees commit distinct claim files from the SAME base commit (classic parallel-Dirk race)
    (wt1 / "claims" / "pending").mkdir(parents=True, exist_ok=True)
    (wt1 / "claims" / "pending" / "pending_11111111.json").write_text('{"id": 1}\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(wt1), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(wt1), "commit", "-q", "-m", "claim(dirk): paper 1"], check=True)

    (wt2 / "claims" / "pending").mkdir(parents=True, exist_ok=True)
    (wt2 / "claims" / "pending" / "pending_22222222.json").write_text('{"id": 2}\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(wt2), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(wt2), "commit", "-q", "-m", "claim(dirk): paper 2"], check=True)

    r1 = cpq.push_worktree(
        wt1,
        remove=True,
        record_meta={"paper": "Paper 1 (2020)", "pmid": "10000001", "claim_count": 1, "claim_ids": ["pending_11111111"], "processed_date": "2026-12-10"},
    )
    r2 = cpq.push_worktree(
        wt2,
        remove=True,
        record_meta={"paper": "Paper 2 (2021)", "pmid": "10000002", "claim_count": 1, "claim_ids": ["pending_22222222"], "processed_date": "2026-12-10"},
    )
    assert r1["removed"] is True and r2["removed"] is True
    assert not wt1.exists() and not wt2.exists()

    # Verify both claims and both processed.md rows landed cleanly on origin/main
    processed = subprocess.check_output(
        ["git", "--git-dir", str(origin), "show", "main:literature/processed.md"], text=True
    )
    assert "10000001" in processed and "10000002" in processed
    files = subprocess.check_output(
        ["git", "--git-dir", str(origin), "ls-tree", "-r", "--name-only", "main", "claims/pending"], text=True
    )
    assert "pending_11111111.json" in files and "pending_22222222.json" in files


def test_append_run_log_writes_valid_jsonl_lines(tmp_path):
    log_path = tmp_path / "swarm_memory" / "claim_pipeline_runs_log.jsonl"
    rec1 = {"run_id": "20261210T190000Z_aaa111", "papers_attempted": 3, "completed_through_rey": 3}
    rec2 = {"run_id": "20261210T200000Z_bbb222", "papers_attempted": 10, "completed_through_rey": 9}

    r1 = cpq.append_run_log(log_path, rec1)
    assert r1["run_id"] == rec1["run_id"]

    rec_file = tmp_path / "rec2.json"
    rec_file.write_text(json.dumps(rec2), encoding="utf-8")
    rc = cpq.main(["--repo-root", str(tmp_path), "log-run", "--record-file", str(rec_file), "--log-file", str(log_path)])
    assert rc == 0

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    parsed = [json.loads(ln) for ln in lines]
    assert [p["run_id"] for p in parsed] == [rec1["run_id"], rec2["run_id"]]
    assert all("logged_at" in p for p in parsed)
