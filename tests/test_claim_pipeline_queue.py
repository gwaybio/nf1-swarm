"""Offline unit + real-git tests for scripts/claim_pipeline_queue.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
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
        unpaywall_resolver=lambda doi: None,
        pmc_oa_checker=lambda pmcid: True,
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
        unpaywall_resolver=lambda doi: None,
        pmc_oa_checker=lambda pmcid: True,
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
    log_path = tmp_path / "logs" / "claim_pipeline_runs_log.jsonl"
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


def _git_run(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def test_stale_checkout_dedups_and_lists_against_origin_main_and_local_union(tmp_path):
    """Regression test: a stale local checkout behind origin/main must still exclude origin/main PMIDs."""
    origin = tmp_path / "origin.git"
    stale = tmp_path / "stale-checkout"
    updater = tmp_path / "updater-checkout"

    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(stale)], check=True)
    for k, v in (("user.name", "Test"), ("user.email", "test@example.com")):
        _git_run(stale, "config", k, v)

    # Initial commit: only C0001 and processed.md (no claims/pending, no claims/rejected, no queue.md)
    (stale / "claims" / "accepted").mkdir(parents=True)
    (stale / "literature").mkdir(parents=True)
    (stale / "claims" / "accepted" / "C0001.json").write_text(
        json.dumps({"source_pmid": "PMID:22222222"}), encoding="utf-8"
    )
    (stale / "literature" / "processed.md").write_text(
        "# Processed Literature\n\n"
        "| Paper | PMID | Claims extracted | Date processed | Claim IDs |\n"
        "|-------|------|-----------------|----------------|-----------|\n"
        "| Base 2020 | 33333333 | 1 | 2026-12-01 | C0001 |\n",
        encoding="utf-8",
    )
    _git_run(stale, "add", "-A")
    _git_run(stale, "commit", "-q", "-m", "init")
    _git_run(stale, "push", "-q", "origin", "main")

    # Separate clone pushes newer commits to origin/main while `stale` is never pulled
    subprocess.run(["git", "clone", "-q", str(origin), str(updater)], check=True)
    for k, v in (("user.name", "Test"), ("user.email", "test@example.com")):
        _git_run(updater, "config", k, v)
    (updater / "claims" / "pending").mkdir(parents=True, exist_ok=True)
    (updater / "claims" / "rejected").mkdir(parents=True, exist_ok=True)
    (updater / "claims" / "accepted" / "C0002.json").write_text(
        json.dumps({"source_pmid": "PMID:91111111"}), encoding="utf-8"
    )
    (updater / "claims" / "pending" / "pending_12345678.json").write_text(
        json.dumps({"source_pmid": "92222222"}), encoding="utf-8"
    )
    (updater / "claims" / "rejected" / "R0001.json").write_text(
        json.dumps({"source_pmid": "PMID:93333333"}), encoding="utf-8"
    )
    with (updater / "literature" / "processed.md").open("a", encoding="utf-8") as fh:
        fh.write("| Newer 2024 | 94444444 | 3 | 2026-12-10 | C0002 |\n")
    (updater / "literature" / "queue.md").write_text(
        "- `[PENDING]` Queued on origin — PMID:95555555\n", encoding="utf-8"
    )
    _git_run(updater, "add", "-A")
    _git_run(updater, "commit", "-q", "-m", "remote wave processed")
    _git_run(updater, "push", "-q", "origin", "main")

    # Add an uncommitted local claim + local gitignored PDF in `stale` to verify union semantics
    (stale / "claims" / "pending").mkdir(parents=True, exist_ok=True)
    (stale / "claims" / "pending" / "pending_local001.json").write_text(
        json.dumps({"source_pmid": "PMID:96666666"}), encoding="utf-8"
    )
    pdf_dir = stale / "literature" / "paywalled_pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    (pdf_dir / "PMID97777777_LocalOnly.pdf").write_bytes(b"%PDF-1.4")

    # Sanity check: none of the remote files exist in stale's working tree
    assert not (stale / "claims" / "accepted" / "C0002.json").exists()
    assert not (stale / "literature" / "queue.md").exists()
    assert "94444444" not in (stale / "literature" / "processed.md").read_text(encoding="utf-8")

    # 1. dedup_pmids fetches origin/main and catches all remote + local PMIDs without double-counting C0001
    dedup = cpq.dedup_pmids(
        [
            "22222222",
            "91111111",
            "92222222",
            "93333333",
            "94444444",
            "95555555",
            "96666666",
            "98888888",
        ],
        repo_root=stale,
        issues=[],
    )
    assert dedup["new"] == ["98888888"]
    by_pmid = {d["pmid"]: d["reasons"] for d in dedup["duplicates"]}
    assert by_pmid["22222222"] == ["in_claims:1"]
    assert by_pmid["91111111"] == ["in_claims:1"]
    assert by_pmid["92222222"] == ["in_claims:1"]
    assert by_pmid["93333333"] == ["in_claims:1"]
    assert "in_processed_md" in by_pmid["94444444"]
    assert "in_queue_md" in by_pmid["95555555"]
    assert by_pmid["96666666"] == ["in_claims:1"]

    # 2. list_ready_issues excludes remote claims/processed + local claims, keeps queued/local-PDF/new OA
    issues = [
        {"number": 290, "state": "OPEN", "title": "[DIRK] Read: Remote accepted — PMID:91111111 — OA", "body": "PMC1", "labels": [{"name": "dirk"}]},
        {"number": 291, "state": "OPEN", "title": "[DIRK] Read: Remote pending — PMID:92222222 — OA", "body": "PMC2", "labels": [{"name": "dirk"}]},
        {"number": 292, "state": "OPEN", "title": "[DIRK] Read: Remote rejected — PMID:93333333 — OA", "body": "PMC3", "labels": [{"name": "dirk"}]},
        {"number": 293, "state": "OPEN", "title": "[DIRK] Read: Remote processed — PMID:94444444 — OA", "body": "PMC4", "labels": [{"name": "dirk"}]},
        {"number": 294, "state": "OPEN", "title": "[DIRK] Read: Remote queued — PMID:95555555 — OA", "body": "PMC5", "labels": [{"name": "dirk"}]},
        {"number": 295, "state": "OPEN", "title": "[DIRK] Read: Local pending — PMID:96666666 — OA", "body": "PMC6", "labels": [{"name": "dirk"}]},
        {"number": 296, "state": "OPEN", "title": "[DIRK] Read: Local PDF — PMID:97777777 — PAYWALLED", "body": "**Full text status:** NOT READY", "labels": [{"name": "dirk"}]},
        {"number": 297, "state": "OPEN", "title": "[DIRK] Read: Brand new OA — PMID:98888888 — OA", "body": "PMC8", "labels": [{"name": "dirk"}]},
    ]
    ready = cpq.list_ready_issues(stale, issues, limit=50, oa_only=True)
    assert [r["issue_number"] for r in ready] == [294, 296, 297]
    item296 = next(r for r in ready if r["issue_number"] == 296)
    assert item296["local_pdf"].endswith("PMID97777777_LocalOnly.pdf")

    # 3. queue_cited_pmids skips origin/main claims, processed, and queue.md PMIDs
    fake_meta = {
        "98888888": {
            "pmid": "98888888",
            "title": "New primary study.",
            "journal": "Genet Med",
            "year": "2025",
            "authors": ["Alpha A"],
            "doi": "10.1000/new",
            "pmcid": "PMC9999999",
        }
    }
    queued = cpq.queue_cited_pmids(
        ["91111111", "94444444", "95555555", "98888888"],
        repo_root=stale,
        dry_run=True,
        issues=[],
        verifier=lambda p: fake_meta[p],
        pmc_oa_checker=lambda pmcid: True,
        sleep_seconds=0,
    )
    assert [c["pmid"] for c in queued["created"]] == ["98888888"]
    assert {d["pmid"] for d in queued["duplicates"]} == {"91111111", "94444444", "95555555"}

    # 4. collect_claim_source_pmids called directly also unions origin/main + local cleanly
    direct_claims = cpq.collect_claim_source_pmids(stale, fetch=False)
    assert direct_claims["22222222"] == ["claims/accepted/C0001.json"]
    assert direct_claims["91111111"] == ["claims/accepted/C0002.json"]
    assert direct_claims["96666666"] == ["claims/pending/pending_local001.json"]

    # 5. --no-fetch skips git fetch; default fetch picks up a brand-new remote commit
    (updater / "claims" / "accepted" / "C0003.json").write_text(
        json.dumps({"source_pmid": "PMID:99999999"}), encoding="utf-8"
    )
    _git_run(updater, "add", "-A")
    _git_run(updater, "commit", "-q", "-m", "second remote wave")
    _git_run(updater, "push", "-q", "origin", "main")

    no_fetch = cpq.dedup_pmids(["99999999"], repo_root=stale, issues=[], fetch=False)
    assert no_fetch["new"] == ["99999999"]
    with_fetch = cpq.dedup_pmids(["99999999"], repo_root=stale, issues=[], fetch=True)
    assert with_fetch["new"] == []
    assert with_fetch["duplicates"][0]["reasons"] == ["in_claims:1"]


def test_git_repo_without_origin_and_nested_non_git_dir_fallback(tmp_path, capsys):
    """Non-git dirs, subdirs inside a git repo, and git repos without origin/main work without error."""
    # Git repo with no origin remote and no claims/ or queue.md
    local_git = tmp_path / "no-origin"
    local_git.mkdir()
    _git_run(local_git, "init", "-q", "-b", "main")
    for k, v in (("user.name", "Test"), ("user.email", "test@example.com")):
        _git_run(local_git, "config", k, v)
    (local_git / "literature").mkdir()
    (local_git / "literature" / "processed.md").write_text("| Solo 2021 | 12121212 | 1 | 2026-12-01 | C1 |\n", encoding="utf-8")
    _git_run(local_git, "add", "-A")
    _git_run(local_git, "commit", "-q", "-m", "local only")

    res = cpq.dedup_pmids(["12121212", "34343434"], repo_root=local_git, issues=[])
    assert res["new"] == ["34343434"]
    assert res["duplicates"] == [{"pmid": "12121212", "reasons": ["in_processed_md"]}]

    # Non-git subdirectory nested inside a git repo must not inherit the enclosing repo's git refs
    nested = local_git / "isolated_subdir"
    nested.mkdir()
    nested_res = cpq.dedup_pmids(["12121212"], repo_root=nested, issues=[])
    assert nested_res["new"] == ["12121212"]

    # CLI smoke test with --offline and --no-fetch
    rc = cpq.main(
        ["--repo-root", str(local_git), "dedup-check", "--offline", "--no-fetch", "--pmids", "12121212", "34343434"]
    )
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["new"] == ["34343434"]


def test_issue_is_oa_ready_recognizes_unpaywall_pdf_body():
    issue = {
        "number": 500,
        "state": "OPEN",
        "title": "[DIRK] Read: MDPI NF1 study — PMID:90000010",
        "body": "**Full text status:** READY — Unpaywall OA PDF verified (Unpaywall PDF: https://www.mdpi.com/example/pdf)",
        "labels": [{"name": "dirk"}],
    }
    assert cpq._issue_is_oa_ready(issue) is True


def test_queue_cited_promotes_verified_unpaywall_pdf_to_oa(tmp_path):
    root = _make_fake_repo(tmp_path)
    fake_meta = {
        "90000009": {
            "pmid": "90000009",
            "title": "MDPI Gold OA NF1 study.",
            "journal": "Cancers (Basel)",
            "year": "2024",
            "authors": ["Alpha A", "Beta B"],
            "doi": "10.3390/cancers16010001",
            "pmcid": None,
        },
        "90000010": {
            "pmid": "90000010",
            "title": "Blocked paywalled NF1 study.",
            "journal": "Closed J",
            "year": "2024",
            "authors": ["Gamma G"],
            "doi": "10.1000/closed",
            "pmcid": None,
        },
    }

    def fake_unpaywall(doi: str) -> str | None:
        if doi == "10.3390/cancers16010001":
            return "https://www.mdpi.com/2072-6694/16/1/1/pdf"
        return None

    res = cpq.queue_cited_pmids(
        ["90000009", "90000010"],
        repo_root=root,
        source_issue=40,
        oa_only=True,
        dry_run=True,
        issues=[],
        verifier=lambda p: fake_meta[p],
        unpaywall_resolver=fake_unpaywall,
        sleep_seconds=0,
    )
    assert [c["pmid"] for c in res["created"]] == ["90000009"]
    assert res["created"][0]["access"] == "OA"
    assert "— OA" in res["created"][0]["title"]
    assert res["skipped_non_oa"] == ["90000010"]

    title, body, tag = cpq.format_dirk_issue(
        {**fake_meta["90000009"], "unpaywall_pdf_url": "https://www.mdpi.com/2072-6694/16/1/1/pdf"},
        source_issue=40,
    )
    assert tag == "OA"
    assert "— OA" in title
    assert "Unpaywall PDF: https://www.mdpi.com/2072-6694/16/1/1/pdf" in body
    assert "@" not in title and "@" not in body


def test_rescue_paywalled_dry_run_promotes_verified_pdf_without_mutating_github(tmp_path, monkeypatch):
    root = _make_fake_repo(tmp_path)
    issues = [
        {
            "number": 100,
            "state": "OPEN",
            "title": "[DIRK] Read: Already OA — PMID:81000001 — OA",
            "body": "PMC111",
            "labels": [{"name": "dirk"}],
        },
        {
            "number": 101,
            "state": "OPEN",
            "title": "[DIRK] Read: Already processed — PMID:22222222 — PAYWALLED",
            "body": "**DOI:** 10.3390/already",
            "labels": [{"name": "dirk"}],
        },
        {
            "number": 102,
            "state": "OPEN",
            "title": "[DIRK] Read: No DOI — PMID:81000002 — PAYWALLED",
            "body": "**Full text status:** NOT READY",
            "labels": [{"name": "dirk"}],
        },
        {
            "number": 103,
            "state": "OPEN",
            "title": "[DIRK] Read: Not OA — PMID:81000003 — PAYWALLED",
            "body": "**DOI:** 10.1000/closed",
            "labels": [{"name": "dirk"}],
        },
        {
            "number": 104,
            "state": "OPEN",
            "title": "[DIRK] Read: Blocked 403 — PMID:81000004 — PAYWALLED",
            "body": "**DOI:** 10.1000/blocked403",
            "labels": [{"name": "dirk"}],
        },
        {
            "number": 105,
            "state": "OPEN",
            "title": "[DIRK] Read: MDPI Gold OA — PMID:81000005 — PAYWALLED",
            "body": "**DOI:** 10.3390/cancers16010005",
            "labels": [{"name": "dirk"}],
        },
    ]

    def fake_unpaywall_lookup(doi: str) -> str | None:
        return {
            "10.1000/blocked403": "https://www.oncotarget.com/403/pdf",
            "10.3390/cancers16010005": "https://www.mdpi.com/2072-6694/16/1/5/pdf",
        }.get(doi)

    def fake_pdf_verifier(url: str) -> bool:
        return url.startswith("https://www.mdpi.com/")

    real_run = cpq.subprocess.run

    def fail_gh_subprocess(cmd, *args, **kwargs):
        if cmd and cmd[0] == "gh":
            raise AssertionError("dry-run must never invoke gh CLI mutations")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(cpq.subprocess, "run", fail_gh_subprocess)
    report = cpq.rescue_paywalled_issues(
        root,
        issues,
        limit=10,
        apply=False,
        pace_seconds=0,
        fetch=False,
        doi_fetcher=lambda pmids: {},
        unpaywall_lookup=fake_unpaywall_lookup,
        pdf_verifier=fake_pdf_verifier,
    )
    assert report["dry_run"] is True
    assert report["scanned"] == 4
    assert report["checked_with_doi"] == 3
    assert report["rescued_count"] == 1
    assert report["skipped_no_doi"] == 1
    assert report["skipped_not_oa"] == 1
    assert report["skipped_non_pdf"] == 1
    rescued = report["rescued"][0]
    assert rescued["issue_number"] == 105
    assert rescued["pmid"] == "81000005"
    assert rescued["new_title"] == "[DIRK] Read: MDPI Gold OA — PMID:81000005 — OA"
    assert rescued["unpaywall_pdf_url"] == "https://www.mdpi.com/2072-6694/16/1/5/pdf"
    assert rescued["applied"] is False


def test_queue_cited_updates_issues_list_in_place_for_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _make_fake_repo(tmp_path)
    issues: list[dict] = []

    def fake_verify(pmid: str) -> dict:
        return {
            "pmid": pmid,
            "pmcid": "PMC9999999",
            "title": "Cached OA Test Paper",
            "authors": ["Smith A"],
            "journal": "Nature",
            "year": "2024",
            "doi": "10.1000/test",
            "pub_types": ["Journal Article"],
        }

    orig_run = cpq.subprocess.run

    class _FakeRes:
        returncode = 0
        stdout = "https://github.com/gwaybio/nf1-swarm/issues/9999\n"

    def fake_run(cmd, *a, **kw):
        if cmd and cmd[0] == "gh":
            return _FakeRes()
        return orig_run(cmd, *a, **kw)

    monkeypatch.setattr(cpq.subprocess, "run", fake_run)

    res1 = cpq.queue_cited_pmids(
        ["99887766"],
        repo_root=root,
        source_issue=1,
        issues=issues,
        verifier=fake_verify,
        unpaywall_resolver=lambda doi: None,
        pmc_oa_checker=lambda pmcid: True,
        sleep_seconds=0,
        fetch=False,
    )
    assert len(res1["created"]) == 1
    assert len(issues) == 1
    assert issues[0]["number"] == 9999
    assert issues[0]["state"] == "OPEN"

    # Second call with the same in-memory issues list deduplicates without creating a second issue.
    res2 = cpq.queue_cited_pmids(
        ["99887766"],
        repo_root=root,
        source_issue=2,
        issues=issues,
        verifier=fake_verify,
        unpaywall_resolver=lambda doi: None,
        pmc_oa_checker=lambda pmcid: True,
        sleep_seconds=0,
        fetch=False,
    )
    assert res2["created"] == []
    assert len(res2["duplicates"]) == 1


def test_list_ready_deduplicates_duplicate_pmid_issues_keeping_lowest_number(tmp_path: Path) -> None:
    root = _make_fake_repo(tmp_path)
    issues = [
        # Unsorted duplicate pair: #7564 listed before #7546 -> must keep #7546
        {"number": 7564, "state": "OPEN", "title": "[DIRK] Read: Dup newer — PMID:42999379 — OA", "body": "PMC111", "labels": [{"name": "dirk"}]},
        {"number": 7546, "state": "OPEN", "title": "[DIRK] Read: Orig older — PMID:42999379 — OA", "body": "PMC111", "labels": [{"name": "dirk"}]},
        # Paywalled lower-numbered issue + OA higher-numbered sibling -> under oa_only=True, keeps #7551 (and skips #7552)
        {"number": 7550, "state": "OPEN", "title": "[DIRK] Read: Paywalled older — PMID:42999380 — PAYWALLED", "body": "**Full text status:** NOT READY", "labels": [{"name": "dirk"}]},
        {"number": 7551, "state": "OPEN", "title": "[DIRK] Read: OA sibling — PMID:42999380 — OA", "body": "PMC222", "labels": [{"name": "dirk"}]},
        {"number": 7552, "state": "OPEN", "title": "[DIRK] Read: OA second dup — PMID:42999380 — OA", "body": "PMC222", "labels": [{"name": "dirk"}]},
        # Distinct third PMID to verify duplicates do not consume limit slots
        {"number": 7570, "state": "OPEN", "title": "[DIRK] Read: Distinct — PMID:42999381 — OA", "body": "PMC333", "labels": [{"name": "dirk"}]},
    ]

    ready_oa = cpq.list_ready_issues(root, issues, limit=3, oa_only=True, fetch=False)
    assert [(r["issue_number"], r["pmid"]) for r in ready_oa] == [
        (7546, "42999379"),
        (7551, "42999380"),
        (7570, "42999381"),
    ]

    ready_all = cpq.list_ready_issues(root, issues, limit=10, oa_only=False, fetch=False)
    assert [(r["issue_number"], r["pmid"]) for r in ready_all] == [
        (7546, "42999379"),
        (7550, "42999380"),
        (7570, "42999381"),
    ]


def test_claim_pipeline_deduplicates_by_seen_pmids_across_refreshes() -> None:
    """Verify claim_pipeline.py's queue refill and pop logic never dispatches the same PMID twice."""
    source = (REPO / "scripts" / "workflows" / "claim_pipeline.py").read_text(encoding="utf-8")
    body = source[source.index("attempted_issues: set[int]"):source.index("def maybe_auto_queue")]

    batches = [
        # First refresh includes two issues for the same PMID (with and without PMID: prefix)
        [
            {"issue_number": 7546, "pmid": "42999379"},
            {"issue_number": 7564, "pmid": "PMID:42999379"},
        ],
        # Second refresh returns a new duplicate-PMID sibling alongside a fresh PMID
        [
            {"issue_number": 7580, "pmid": "42999379"},
            {"issue_number": 7581, "pmid": "42999380"},
        ],
        [],
    ]
    call_idx = {"n": 0}

    def fake_run_queue_cli(*_args):
        idx = call_idx["n"]
        call_idx["n"] += 1
        return batches[idx] if idx < len(batches) else []

    env = {
        "MAX_PAPERS": 10,
        "CONCURRENCY": 2,
        "OA_ONLY": True,
        "PRIMARY_ONLY": False,
        "EXPLICIT_ISSUES": [],
        "_ISSUES_CACHE_PATH": None,
        "run_queue_cli": fake_run_queue_cli,
        "log": lambda *_: None,
    }
    exec(body, env)  # noqa: S102 - workflow script cannot be imported directly

    dispatched = []
    while True:
        item = env["pop_next_candidate"]()
        if item is None:
            break
        dispatched.append((item["issue_number"], item["pmid"]))

    assert dispatched == [(7546, "42999379"), (7581, "42999380")]
    assert env["attempted_issues"] == {7546, 7581}
    assert env["seen_pmids"] == {"42999379", "42999380"}


def test_list_ready_skips_needs_pdf_and_blocked_unless_local_pdf_present(tmp_path: Path) -> None:
    root = _make_fake_repo(tmp_path)
    issues = [
        {
            "number": 8073,
            "state": "OPEN",
            "title": "[DIRK] Read: PMC XML disallowed — PMID:12624144 — OA",
            "body": "**Full text status:** READY — PMC1735390",
            "labels": [{"name": "dirk"}, {"name": "Needs-PDF"}],
        },
        {
            "number": 8074,
            "state": "OPEN",
            "title": "[DIRK] Read: Explicitly blocked — PMID:12624145 — OA",
            "body": "**Full text status:** READY — PMC1735391",
            "labels": [{"name": "dirk"}, {"name": "BLOCKED"}, {"name": "ready"}],
        },
        {
            "number": 8075,
            "state": "OPEN",
            "title": "[DIRK] Read: Clean OA — PMID:12624146 — OA",
            "body": "**Full text status:** READY — PMC1735392",
            "labels": [{"name": "dirk"}],
        },
    ]

    # Without local PDFs, both needs-pdf and blocked are skipped (even when oa_only=False)
    assert [i["issue_number"] for i in cpq.list_ready_issues(root, issues, limit=10, oa_only=True, fetch=False)] == [8075]
    assert [i["issue_number"] for i in cpq.list_ready_issues(root, issues, limit=10, oa_only=False, fetch=False)] == [8075]

    # Once a matching local PDF lands in literature/paywalled_pdfs/, needs-pdf is automatically unblocked
    pdf_dir = root / "literature" / "paywalled_pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    (pdf_dir / "PMID12624144_Baralle2003.pdf").write_bytes(b"%PDF-1.4")

    unblocked = cpq.list_ready_issues(root, issues, limit=10, oa_only=True, fetch=False)
    assert [i["issue_number"] for i in unblocked] == [8073, 8075]
    item8073 = next(i for i in unblocked if i["issue_number"] == 8073)
    assert item8073["local_pdf"].endswith("PMID12624144_Baralle2003.pdf")
    assert item8073["oa_ready"] is True


def test_queue_cited_pmc_oa_subset_filter_and_network_fallback(tmp_path: Path) -> None:
    root = _make_fake_repo(tmp_path)
    fake_meta = {
        "91000001": {
            "pmid": "91000001",
            "title": "True PMC OA subset paper.",
            "journal": "PLoS One",
            "year": "2024",
            "authors": ["Alpha A"],
            "doi": "10.1371/oa1",
            "pmcid": "PMC13898751",
        },
        "91000002": {
            "pmid": "91000002",
            "title": "Non-OA PMC XML disallowed paper.",
            "journal": "J Med Genet",
            "year": "2003",
            "authors": ["Baralle M"],
            "doi": "10.1136/jmg.40.3.220",
            "pmcid": "PMC1735390",
        },
        "91000003": {
            "pmid": "91000003",
            "title": "Non-OA PMC rescued by Unpaywall PDF.",
            "journal": "Cancers",
            "year": "2024",
            "authors": ["Beta B"],
            "doi": "10.3390/rescued",
            "pmcid": "PMC1735399",
        },
        "91000004": {
            "pmid": "91000004",
            "title": "PMC paper with transient network check failure.",
            "journal": "Nature",
            "year": "2024",
            "authors": ["Gamma G"],
            "doi": "10.1038/fallback",
            "pmcid": "PMC9990001",
        },
    }

    def fake_pmc_oa_checker(pmcid: str) -> bool | None:
        return {
            "PMC13898751": True,
            "PMC1735390": False,
            "PMC1735399": False,
            "PMC9990001": None,  # simulates network failure -> clean fallback
        }[pmcid]

    def fake_unpaywall(doi: str) -> str | None:
        if doi == "10.3390/rescued":
            return "https://www.mdpi.com/rescued.pdf"
        return None

    res_all = cpq.queue_cited_pmids(
        ["91000001", "91000002", "91000003", "91000004"],
        repo_root=root,
        oa_only=False,
        dry_run=True,
        issues=[],
        verifier=lambda p: fake_meta[p],
        unpaywall_resolver=fake_unpaywall,
        pmc_oa_checker=fake_pmc_oa_checker,
        sleep_seconds=0,
        fetch=False,
    )
    by_pmid = {c["pmid"]: c for c in res_all["created"]}
    assert by_pmid["91000001"]["access"] == "OA"
    assert by_pmid["91000002"]["access"] == "PAYWALLED"
    assert "— PAYWALLED" in by_pmid["91000002"]["title"]
    assert by_pmid["91000003"]["access"] == "OA"
    assert by_pmid["91000004"]["access"] == "OA"

    # Under oa_only=True, non-OA PMC paper without Unpaywall PDF is skipped
    res_oa = cpq.queue_cited_pmids(
        ["91000001", "91000002", "91000003", "91000004"],
        repo_root=root,
        oa_only=True,
        dry_run=True,
        issues=[],
        verifier=lambda p: fake_meta[p],
        unpaywall_resolver=fake_unpaywall,
        pmc_oa_checker=fake_pmc_oa_checker,
        sleep_seconds=0,
        fetch=False,
    )
    assert [c["pmid"] for c in res_oa["created"]] == ["91000001", "91000003", "91000004"]
    assert res_oa["skipped_non_oa"] == ["91000002"]

    # Formatted non-OA PMC issue is recognized as NOT ready by _issue_is_oa_ready
    title, body, tag = cpq.format_dirk_issue({**fake_meta["91000002"], "pmc_open_access": False})
    assert tag == "PAYWALLED"
    assert cpq._issue_is_oa_ready({"title": title, "body": body, "labels": [{"name": "dirk"}]}) is False


def test_needs_pdf_block_summary_and_label_helper(tmp_path: Path) -> None:
    assert cpq.is_needs_pdf_block_summary("Blocked: full text unavailable via PMC XML; needs local PDF in paywalled_pdfs.") is True
    assert cpq.is_needs_pdf_block_summary("PMC XML disallowed and no abstract available.") is True
    assert cpq.is_needs_pdf_block_summary("Duplicate paper already in literature/processed.md.") is False
    assert cpq.is_needs_pdf_block_summary("") is False

    calls: list[list[str]] = []

    class _OkRes:
        returncode = 0

    def fake_runner(cmd, **_kwargs):
        calls.append(cmd)
        return _OkRes()

    # Non-blocked status or unrelated summary must not invoke gh
    assert cpq.maybe_label_needs_pdf(8073, "Full text unavailable", repo_root=tmp_path, final_status="dirk_skipped", runner=fake_runner) is False
    assert cpq.maybe_label_needs_pdf(8073, "Duplicate paper", repo_root=tmp_path, final_status="dirk_blocked", runner=fake_runner) is False
    assert calls == []

    # Matching dirk_blocked summary invokes gh issue edit --add-label needs-pdf
    assert cpq.maybe_label_needs_pdf(8073, "Full text unavailable; needs local PDF", repo_root=tmp_path, final_status="dirk_blocked", runner=fake_runner) is True
    assert calls == [["gh", "issue", "edit", "8073", "--add-label", "needs-pdf"]]

    # Failures/rate-limits are non-fatal and return False
    def failing_runner(_cmd, **_kwargs):
        raise RuntimeError("gh rate limited")

    assert cpq.maybe_label_needs_pdf(8073, "Full text unavailable", repo_root=tmp_path, final_status="dirk_blocked", runner=failing_runner) is False
