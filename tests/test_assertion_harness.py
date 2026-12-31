"""Tests for the Assertion harness deterministic spine (H1–H5)."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import jsonschema
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = REPO_ROOT / "scientific-governance" / "claim-validation-harness"
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(HARNESS_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import assertion_validator as av  # noqa: E402
import reserve_assertion_id as rai  # noqa: E402


@pytest.fixture
def fake_claims_dir(tmp_path: Path) -> Path:
    cdir = tmp_path / "claims" / "accepted"
    cdir.mkdir(parents=True)
    claims = [
        {"claim_id": "C0001", "status": "accepted", "source_pmid": "PMID:10000001", "claim_text": "Trial 1 showed benefit."},
        {"claim_id": "C0002", "status": "accepted", "source_pmid": "PMID:10000002", "claim_text": "Trial 2 replicated benefit."},
        {"claim_id": "C0003", "status": "accepted", "source_pmid": "PMID:10000003", "claim_text": "Trial 3 showed null effect."},
        {"claim_id": "C0004", "status": "accepted", "source_pmid": "PMID:10000001", "claim_text": "Second claim from Trial 1."},
    ]
    for c in claims:
        (cdir / f"{c['claim_id']}.json").write_text(json.dumps(c), encoding="utf-8")
    return cdir


def _valid_established_assertion() -> dict:
    return {
        "schema_version": "1.0.0",
        "assertion_id": "pending_a1b2c3d4",
        "status": "pending",
        "question": "Does selumetinib shrink inoperable plexiform neurofibromas in children with NF1?",
        "statement": "Selumetinib achieves partial volumetric shrinkage of inoperable plexiform neurofibromas across independent pediatric cohorts, with manageable GI and dermatologic toxicity.",
        "scope": "Applies to children and adolescents with symptomatic inoperable NF1 plexiform neurofibromas; does not extend to cutaneous neurofibromas or MPNSTs.",
        "verdict": "established",
        "independent_study_count": 2,
        "argument": [
            {"claim_id": "C0001", "role": "supports", "contribution": "Phase 1 cohort (PMID:10000001) reported partial volumetric responses."},
            {"claim_id": "C0002", "role": "supports", "contribution": "Independent Phase 2 cohort (PMID:10000002) replicated volumetric shrinkage."},
        ],
        "still_open": "Optimal treatment duration and long-term pediatric cardiac safety remain open.",
        "derivation": {
            "trigger": "asked_pi",
            "corpus_commit": "0000000",
            "question_curies": ["MONDO:0018975", "HP:0009732", "CHEBI:90227"],
            "tools_run": [
                {
                    "method": "search",
                    "purpose": "primary",
                    "args": {"query": "selumetinib plexiform neurofibroma pediatric"},
                    "returned_claim_ids": ["C0001", "C0002"],
                    "truncated": False,
                },
                {
                    "method": "search",
                    "purpose": "counter_search",
                    "args": {"query": "selumetinib failure progression no response"},
                    "returned_claim_ids": ["C0004"],
                    "truncated": False,
                },
            ],
            "claims_read": ["C0001", "C0002", "C0004"],
        },
        "curation_history": [
            {"event": "proposed", "agent": "Stan", "date": "2026-12-27", "note": "Initial proposal"}
        ],
    }


def test_assertion_schema_is_valid_draft7():
    schema = av.load_schema()
    jsonschema.Draft7Validator.check_schema(schema)
    contract = av.load_contract()
    assert set(contract["verdicts"].keys()) == {"established", "supported", "conflicting", "refuted", "insufficient"}


def test_valid_established_assertion_passes(fake_claims_dir: Path):
    data = _valid_established_assertion()
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert res.ok, res.errors


def test_fabricated_pmid_is_rejected(fake_claims_dir: Path):
    """Exact pilot failure mode: PMID:16773141 typed from memory must fail H2."""
    data = _valid_established_assertion()
    data["still_open"] = "Missing landmark mechanism paper PMID:16773141 from corpus."
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("16773141" in e for e in res.errors)


def test_confidence_score_is_forbidden(fake_claims_dir: Path):
    data = _valid_established_assertion()
    data["confidence_score"] = 0.92
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("confidence_score" in e for e in res.errors)


def test_missing_or_unaccepted_claim_id_is_rejected(fake_claims_dir: Path):
    data = _valid_established_assertion()
    data["argument"].append({"claim_id": "C9999", "role": "context", "contribution": "Nonexistent claim."})
    data["derivation"]["claims_read"].append("C9999")
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("C9999" in e for e in res.errors)


def test_study_count_inflation_is_rejected(fake_claims_dir: Path):
    """Two claims from the SAME paper (C0001 + C0004, both PMID:10000001) cannot count as 2 independent studies."""
    data = _valid_established_assertion()
    data["argument"] = [
        {"claim_id": "C0001", "role": "supports", "contribution": "First outcome in Trial 1."},
        {"claim_id": "C0004", "role": "supports", "contribution": "Second outcome in same Trial 1."},
    ]
    data["independent_study_count"] = 2
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("exceeds distinct source PMIDs" in e for e in res.errors)


def test_established_rejects_unexplained_or_imbalanced_challenging_claim(fake_claims_dir: Path):
    data = _valid_established_assertion()
    data["argument"].append({"claim_id": "C0003", "role": "challenges", "contribution": "Null result in Trial 3."})
    data["derivation"]["claims_read"].append("C0003")
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("established" in e and "challenges" in e for e in res.errors)


def test_established_allows_explained_minority_challenge_with_preponderance(tmp_path: Path):
    cdir = tmp_path / "claims" / "accepted"
    cdir.mkdir(parents=True)
    for cid, pmid in [("C0001", "PMID:10000001"), ("C0002", "PMID:10000002"), ("C0003", "PMID:10000003"), ("C0004", "PMID:10000004")]:
        (cdir / f"{cid}.json").write_text(
            json.dumps({"claim_id": cid, "status": "accepted", "source_pmid": pmid, "claim_text": f"Study {cid}."}),
            encoding="utf-8",
        )
    data = _valid_established_assertion()
    data["independent_study_count"] = 3
    data["argument"] = [
        {"claim_id": "C0001", "role": "supports", "contribution": "Independent cohort 1 (PMID:10000001) showed volumetric shrinkage."},
        {"claim_id": "C0002", "role": "supports", "contribution": "Independent cohort 2 (PMID:10000002) replicated volumetric shrinkage."},
        {"claim_id": "C0003", "role": "supports", "contribution": "Independent cohort 3 (PMID:10000003) confirmed durable partial responses."},
        {
            "claim_id": "C0004",
            "role": "challenges",
            "contribution": "Small retrospective adult subgroup (PMID:10000004) showed lower response rate, explained by adult age and shorter follow-up outside pediatric scope.",
        },
    ]
    data["derivation"]["claims_read"] = ["C0001", "C0002", "C0003", "C0004"]
    data["derivation"]["tools_run"][0]["returned_claim_ids"] = ["C0001", "C0002", "C0003", "C0004"]
    res = av.validate_assertion_dict(data, claims_dir=cdir)
    assert res.ok, res.errors

    # Short/unexplained challenge contribution must still fail
    data_short = copy.deepcopy(data)
    data_short["argument"][3]["contribution"] = "Null in C0004."
    res_short = av.validate_assertion_dict(data_short, claims_dir=cdir)
    assert not res_short.ok
    assert any("substantive explanation" in e for e in res_short.errors)


def test_conflicting_verdict_passes_with_support_and_challenge(fake_claims_dir: Path):
    data = _valid_established_assertion()
    data["verdict"] = "conflicting"
    data["argument"] = [
        {"claim_id": "C0001", "role": "supports", "contribution": "Trial 1 found benefit."},
        {"claim_id": "C0003", "role": "challenges", "contribution": "Trial 3 found null result."},
    ]
    data["derivation"]["claims_read"] = ["C0001", "C0003"]
    data["derivation"]["tools_run"][0]["returned_claim_ids"] = ["C0001", "C0003"]
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert res.ok, res.errors


def test_ignoring_mandatory_search_route_is_rejected(fake_claims_dir: Path):
    """Exact Run 3 failure mode: using only text --query instead of primary search must fail H2."""
    data = _valid_established_assertion()
    data["derivation"]["tools_run"][0]["method"] = "text"
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("primary 'search'" in e for e in res.errors)


def test_missing_or_duplicate_counter_search_is_rejected(fake_claims_dir: Path):
    data = _valid_established_assertion()
    # Same args as primary -> not a genuine counter-search
    data["derivation"]["tools_run"][1]["args"] = copy.deepcopy(data["derivation"]["tools_run"][0]["args"])
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("distinct args/query" in e for e in res.errors)


def test_empty_primary_search_rejected_for_supported_but_allowed_for_insufficient(fake_claims_dir: Path):
    data = _valid_established_assertion()
    data["verdict"] = "supported"
    data["derivation"]["tools_run"][0]["returned_claim_ids"] = []
    res = av.validate_assertion_dict(data, claims_dir=fake_claims_dir)
    assert not res.ok
    assert any("returned 0 usable claim IDs" in e for e in res.errors)

    # Now switch to honest insufficient verdict with 2 distinct empty searches
    insuff = copy.deepcopy(data)
    insuff["verdict"] = "insufficient"
    insuff["independent_study_count"] = 0
    insuff["argument"] = []
    insuff["derivation"]["claims_read"] = []
    insuff["derivation"]["tools_run"][1]["returned_claim_ids"] = []
    res2 = av.validate_assertion_dict(insuff, claims_dir=fake_claims_dir)
    assert res2.ok, res2.errors


def test_h3_lifecycle_propose_return_accept_supersede_and_reject(tmp_path: Path, fake_claims_dir: Path):
    adir = tmp_path / "assertions"
    base = _valid_established_assertion()
    base.pop("assertion_id")
    base.pop("status")
    base["curation_history"] = []

    # 1. Propose
    p1 = rai.propose_assertion(base, assertions_dir=adir, claims_dir=fake_claims_dir)
    assert p1.parent.name == "pending"
    assert p1.stem.startswith("pending_")

    # 2. Agnes returns with feedback
    rai.return_assertion(p1.stem, reason="Check Trial 3 counter-evidence", assertions_dir=adir)
    rec = json.loads(p1.read_text(encoding="utf-8"))
    assert [h["event"] for h in rec["curation_history"]] == ["proposed", "returned"]

    # 3. Agnes accepts -> assertions/accepted/established/A0001.json
    a1 = rai.accept_assertion(p1.stem, assertions_dir=adir, claims_dir=fake_claims_dir, repo_root=None)
    assert a1 == adir / "accepted" / "established" / "A0001.json"
    assert not p1.exists()
    assert av.validate_file(a1, claims_dir=fake_claims_dir).ok

    # 4. New proposal (different verdict: supported) supersedes A0001 -> assertions/accepted/supported/A0002.json
    base_sup = copy.deepcopy(base)
    base_sup["verdict"] = "supported"
    p2 = rai.propose_assertion(base_sup, assertions_dir=adir, claims_dir=fake_claims_dir)
    a2 = rai.accept_assertion(
        p2.stem, supersedes="A0001", assertions_dir=adir, claims_dir=fake_claims_dir, repo_root=None
    )
    assert a2 == adir / "accepted" / "supported" / "A0002.json"
    old_rec = json.loads(a1.read_text(encoding="utf-8"))
    assert old_rec["status"] == "superseded"
    assert old_rec["superseded_by"] == "A0002"
    assert av.validate_file(a1, claims_dir=fake_claims_dir).ok
    assert av.validate_file(a2, claims_dir=fake_claims_dir).ok

    # 5. Reject -> AR0001
    p3 = rai.propose_assertion(base, assertions_dir=adir, claims_dir=fake_claims_dir)
    r1 = rai.reject_assertion(p3.stem, reason="Outruns evidence", assertions_dir=adir, repo_root=None)
    assert r1.name == "AR0001.json"
    assert not p3.exists()
    assert av.validate_file(r1, claims_dir=fake_claims_dir).ok


def test_accepted_assertion_verdict_subfolder_enforcement(tmp_path: Path, fake_claims_dir: Path):
    """Accepted assertions must live in assertions/accepted/<verdict>/A####.json; flat or mismatched folders FAIL."""
    data = _valid_established_assertion()
    data["assertion_id"] = "A0001"
    data["status"] = "accepted"

    # Correct verdict subfolder -> PASS
    good_path = tmp_path / "assertions" / "accepted" / "established" / "A0001.json"
    good_path.parent.mkdir(parents=True)
    good_path.write_text(json.dumps(data), encoding="utf-8")
    res_good = av.validate_file(good_path, claims_dir=fake_claims_dir)
    assert res_good.ok, res_good.errors

    # Flat in assertions/accepted/ -> FAIL
    flat_path = tmp_path / "assertions" / "accepted" / "A0001.json"
    flat_path.write_text(json.dumps(data), encoding="utf-8")
    res_flat = av.validate_file(flat_path, claims_dir=fake_claims_dir)
    assert not res_flat.ok
    assert any("verdict subfolder" in e and "not flat" in e for e in res_flat.errors)

    # Wrong verdict subfolder -> FAIL
    wrong_path = tmp_path / "assertions" / "accepted" / "supported" / "A0001.json"
    wrong_path.parent.mkdir(parents=True)
    wrong_path.write_text(json.dumps(data), encoding="utf-8")
    res_wrong = av.validate_file(wrong_path, claims_dir=fake_claims_dir)
    assert not res_wrong.ok
    assert any("verdict 'established'" in e and "assertions/accepted/supported/" in e for e in res_wrong.errors)

    # Invalid subfolder name under assertions/accepted/ -> FAIL
    bogus_path = tmp_path / "assertions" / "accepted" / "bogus" / "A0001.json"
    bogus_path.parent.mkdir(parents=True)
    bogus_path.write_text(json.dumps(data), encoding="utf-8")
    res_bogus = av.validate_file(bogus_path, claims_dir=fake_claims_dir)
    assert not res_bogus.ok
    assert any("Invalid verdict subfolder" in e for e in res_bogus.errors)

    # Default discovery catches BOTH nested verdict files AND stray flat files
    discovered = av.discover_assertion_files([], assertions_dir=tmp_path / "assertions")
    assert good_path in discovered
    assert flat_path in discovered
    assert wrong_path in discovered
    assert bogus_path in discovered


def test_assertion_pipeline_workflow_syntax_and_no_at_handles():
    import ast
    import re

    wf_path = REPO_ROOT / "scripts" / "workflows" / "assertion_pipeline.py"
    src = wf_path.read_text(encoding="utf-8")
    compile(src, str(wf_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    # Ensure no GitHub @-handle tags appear anywhere in prompts/comments (emails allowed)
    stripped = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "", src)
    assert not re.search(r"@[A-Za-z0-9_-]+", stripped), "Found disallowed @-handle in assertion_pipeline.py"


def test_assertion_pipeline_phase0_dirk_mining_args_and_wiring():
    import discussion_miner as dm

    wf_path = REPO_ROOT / "scripts" / "workflows" / "assertion_pipeline.py"
    src = wf_path.read_text(encoding="utf-8")

    for required_arg in (
        'args.get("mine_papers", 0)',
        'args.get("random_sample", False)',
        'args.get("random_seed", 42)',
        'args.get("mine_batch_size", 5)',
        'args.get("mine_chunk_size", 100)',
        'args.get("fetch_concurrency", 3)',
        'args.get("fetch_delay", 0.4)',
        'args.get("dirk_model")',
    ):
        assert required_arg in src, f"Missing expected Phase 0 arg {required_arg} in assertion_pipeline.py"

    assert '("dirk_model", DIRK_MODEL)' in src
    assert "discussion_miner.py" in src
    assert "spec_from_file_location" in src
    assert '"dirk_mining": dirk_mining_summary' in src
    assert "list-unmined-oa" in src
    assert "Dirk Discussion Miner batch" in src
    # Phase 0 Dirk mining itself must make zero GitHub issue API calls
    dirk_fn_start = src.index("async def run_dirk_discussion_mining()")
    dirk_fn_end = src.index("# ── Main workflow", dirk_fn_start)
    assert "gh issue" not in src[dirk_fn_start:dirk_fn_end]

    # Phase 0b GitHub [QUESTION] issue bridge defaults to False (0 GitHub API calls on bulk runs)
    assert 'INGEST_GITHUB_QUESTIONS = bool(args.get("ingest_github_questions", False))' in src
    assert '"ingest-issues"' in src
    assert "_notify_and_close_question_issue" in src
    assert '"gh", "issue", "comment"' in src
    assert '"gh", "issue", "close"' in src

    # Ensure shared helper module exports all required symbols
    for sym in (
        "slice_discussion_section",
        "is_verbatim_quote",
        "fetch_europe_pmc_discussion",
        "fetch_paper_discussion",
        "build_dirk_discussion_batch_prompt",
        "BATCH_SCHEMA",
        "verify_and_collect_batch_outcomes",
    ):
        assert hasattr(dm, sym), f"Missing symbol {sym} in scripts/discussion_miner.py"


def _init_temp_git_repo_with_worktrees(tmp_path: Path, n_worktrees: int) -> tuple[Path, list[Path]]:
    """Create a temporary git repo with `n_worktrees` sibling worktrees sharing one `.git` dir."""
    import subprocess

    main_repo = tmp_path / "repo"
    main_repo.mkdir()
    git_env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-b", "main"], cwd=main_repo, env=git_env, check=True, capture_output=True)
    (main_repo / "assertions" / "accepted").mkdir(parents=True)
    (main_repo / "assertions" / "rejected").mkdir(parents=True)
    (main_repo / "assertions" / "pending").mkdir(parents=True)
    (main_repo / "README.md").write_text("temp repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=main_repo, env=git_env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=main_repo, env=git_env, check=True, capture_output=True)

    worktrees: list[Path] = []
    for i in range(n_worktrees):
        wt = tmp_path / f"wt_{i}"
        subprocess.run(
            ["git", "worktree", "add", "-b", f"slot-{i}", str(wt), "main"],
            cwd=main_repo,
            env=git_env,
            check=True,
            capture_output=True,
        )
        worktrees.append(wt)
    return main_repo, worktrees


def test_reserve_assertion_id_concurrent_multi_worktree_and_threads_no_collisions(tmp_path: Path):
    """Concurrent multi-process calls across separate git worktrees share one common-dir lock & counter."""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor

    main_repo, worktrees = _init_temp_git_repo_with_worktrees(tmp_path, n_worktrees=4)

    # 1. Multi-process stress across 4 separate worktrees (20 concurrent A-IDs + 8 concurrent AR-IDs)
    worker_code = (
        "import sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r}); "
        "import reserve_assertion_id as rai; "
        "wt = Path(sys.argv[1]); prefix = sys.argv[2]; "
        "print(rai.reserve_assertion_id(prefix, assertions_dir=wt / 'assertions', repo_root=wt))"
    )
    procs: list[tuple[str, subprocess.Popen[str]]] = []
    for idx in range(20):
        wt = worktrees[idx % len(worktrees)]
        procs.append(("A", subprocess.Popen([sys.executable, "-c", worker_code, str(wt), "A"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)))
    for idx in range(8):
        wt = worktrees[idx % len(worktrees)]
        procs.append(("AR", subprocess.Popen([sys.executable, "-c", worker_code, str(wt), "AR"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)))

    a_ids: list[str] = []
    ar_ids: list[str] = []
    for prefix, proc in procs:
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, f"Worker failed: {err}"
        aid = out.strip()
        (a_ids if prefix == "A" else ar_ids).append(aid)

    assert len(a_ids) == 20
    assert len(set(a_ids)) == 20, f"Duplicate A IDs allocated: {a_ids}"
    assert sorted(a_ids) == [f"A{i:04d}" for i in range(1, 21)]

    assert len(ar_ids) == 8
    assert len(set(ar_ids)) == 8, f"Duplicate AR IDs allocated: {ar_ids}"
    assert sorted(ar_ids) == [f"AR{i:04d}" for i in range(1, 9)]

    # Verify shared counter file lives in the common .git directory with exact final values
    counter_file = main_repo / ".git" / rai.COUNTER_FILENAME
    assert counter_file.is_file()
    assert json.loads(counter_file.read_text(encoding="utf-8")) == {"A": 20, "AR": 8}

    # 2. Multi-thread burst in the same process continues monotonically from 21..30
    def _thread_reserve(idx: int) -> str:
        wt = worktrees[idx % len(worktrees)]
        return rai.reserve_next_id("A", assertions_dir=wt / "assertions", repo_root=wt)

    with ThreadPoolExecutor(max_workers=10) as pool:
        thread_ids = list(pool.map(_thread_reserve, range(10)))

    assert len(set(thread_ids)) == 10
    assert sorted(thread_ids) == [f"A{i:04d}" for i in range(21, 31)]


def test_accept_assertion_concurrent_multi_worktree_no_collisions(tmp_path: Path, fake_claims_dir: Path):
    """Reproduces the concurrency-20 Agnes race: parallel accept_assertion across worktrees never collides."""
    import subprocess

    main_repo, worktrees = _init_temp_git_repo_with_worktrees(tmp_path, n_worktrees=4)

    # Seed 3 pending assertions in each of the 4 worktrees (12 total, mixed verdicts -> different subfolders)
    verdicts = ("established", "supported", "established")
    jobs: list[tuple[Path, str]] = []
    for wt in worktrees:
        adir = wt / "assertions"
        for verdict in verdicts:
            base = _valid_established_assertion()
            base.pop("assertion_id")
            base.pop("status")
            base["curation_history"] = []
            base["verdict"] = verdict
            p = rai.propose_assertion(base, assertions_dir=adir, claims_dir=fake_claims_dir)
            jobs.append((wt, p.stem))

    worker_code = (
        "import sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r}); "
        "import reserve_assertion_id as rai; "
        "wt = Path(sys.argv[1]); pending_id = sys.argv[2]; claims_dir = Path(sys.argv[3]); "
        "dest = rai.accept_assertion(pending_id, assertions_dir=wt / 'assertions', claims_dir=claims_dir, repo_root=wt); "
        "print(str(dest))"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", worker_code, str(wt), pending_id, str(fake_claims_dir)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for wt, pending_id in jobs
    ]

    dest_paths: list[Path] = []
    for proc in procs:
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, f"accept_assertion worker failed: {err}"
        dest_paths.append(Path(out.strip()))

    assigned_ids = [p.stem for p in dest_paths]
    assert len(assigned_ids) == 12
    assert len(set(assigned_ids)) == 12, f"Cross-worktree accept_assertion collision: {assigned_ids}"
    assert sorted(assigned_ids) == [f"A{i:04d}" for i in range(1, 13)]

    for dest in dest_paths:
        assert dest.is_file()
        assert av.validate_file(dest, claims_dir=fake_claims_dir).ok

    counter_file = main_repo / ".git" / rai.COUNTER_FILENAME
    assert json.loads(counter_file.read_text(encoding="utf-8")) == {"A": 12, "AR": 0}


def test_assertion_pipeline_speed_optimizations_wiring():
    wf_path = REPO_ROOT / "scripts" / "workflows" / "assertion_pipeline.py"
    src = wf_path.read_text(encoding="utf-8")

    # Default model tiers must remain unchanged (stan_model stays "inherit")
    assert 'STAN_MODEL = str(args.get("stan_model") or "inherit").strip()' in src
    # Optimization #1: pre-warm group_claims cache once before parallel pool
    assert "--warm-cache" in src
    # Optimization #2: single-commit scratch draft flow (Stan read-only, scratch dir cleanup)
    assert "/tmp/nf1_assertions_{RUN_ID}" in src
    assert '"draft_path"' in src
    assert "shutil.rmtree(SCRATCH_DIR, ignore_errors=True)" in src
    # Optimization #4: inline quotes on group_claims.py search
    assert "--with-quotes" in src
    # Optimization #5: link accepted assertion_id back onto backlog.jsonl and skip linked rows
    assert "link-assertions" in src
    assert 'not r.get("assertion_id")' in src
