"""Unit tests for scripts/close_graphed_issues.py and live --apply hook in scripts/build_graph.py."""
from __future__ import annotations

import importlib.util
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


C = _load("close_graphed_issues", "scripts/close_graphed_issues.py")
B = _load("build_graph", "scripts/build_graph.py")


def test_select_closable_issues_strictly_filters_dirk_accepted_and_no_pending():
    open_issues = [
        {"number": 101, "title": "[DIRK] Paper A — PMID:11111111"},
        {"number": 102, "title": "[DIRK] Paper B with pending — PMID:22222222"},
        {"number": 103, "title": "[DIRK] Unprocessed paper — PMID:33333333"},
        {"number": 104, "title": "[DESIGN] Not a paper — PMID:11111111"},
        {"number": 105, "title": "[DIRK] Built filter excludes — PMID:44444444"},
        {"number": 106, "title": "[DIRK] Missing PMID title"},
    ]
    accepted = Counter({"11111111": 5, "22222222": 3, "44444444": 2})
    pending = {"22222222"}
    built = {"11111111", "22222222"}

    got = C.select_closable_issues(open_issues, accepted, pending, built_pmids=built)
    assert got == [{
        "number": 101,
        "pmid": "11111111",
        "accepted_count": 5,
        "title": "[DIRK] Paper A — PMID:11111111",
    }]


def test_scan_claim_pmids_reads_accepted_and_pending(tmp_path: Path):
    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    (tmp_path / "claims" / "accepted" / "C0001.json").write_text(json.dumps({"source_pmid": "PMID:12345678"}))
    (tmp_path / "claims" / "accepted" / "C0002.json").write_text(json.dumps({"source_pmid": "12345678"}))
    (tmp_path / "claims" / "pending" / "pending_aaaaaaaa.json").write_text(json.dumps({"source_pmid": "PMID:99999999"}))

    acc, pen = C.scan_claim_pmids(tmp_path)
    assert acc == Counter({"12345678": 2})
    assert pen == {"99999999"}


def test_close_graphed_issues_dry_run_does_not_call_gh_close(tmp_path: Path, monkeypatch):
    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    (tmp_path / "claims" / "accepted" / "C0001.json").write_text(json.dumps({"source_pmid": "PMID:12345678"}))

    monkeypatch.setattr(C, "fetch_open_issues", lambda root=tmp_path, limit=1000: [
        {"number": 500, "title": "[DIRK] Test — PMID:12345678"},
    ])
    closed_calls = []
    monkeypatch.setattr(C, "close_issue", lambda *a, **kw: closed_calls.append((a, kw)))

    res = C.close_graphed_issues(root=tmp_path, built_pmids={"12345678"}, apply=False, commit_sha="abc1234")
    assert res["eligible"] == 1
    assert res["closed_count"] == 0
    assert res["remaining_eligible"] == 1
    assert closed_calls == []


def test_close_graphed_issues_apply_closes_and_formats_comment(tmp_path: Path, monkeypatch):
    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    (tmp_path / "claims" / "accepted" / "C0001.json").write_text(json.dumps({"source_pmid": "PMID:12345678"}))

    monkeypatch.setattr(C, "fetch_open_issues", lambda root=tmp_path, limit=1000: [
        {"number": 500, "title": "[DIRK] Test — PMID:12345678"},
    ])
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)

    monkeypatch.setattr(C.subprocess, "run", fake_run)
    res = C.close_graphed_issues(root=tmp_path, built_pmids={"12345678"}, apply=True, commit_sha="abc1234")
    assert res["closed_issues"] == [500]
    assert len(calls) == 1
    assert calls[0][:4] == ["gh", "issue", "close", "500"]
    comment = calls[0][5]
    assert comment.startswith("[Kim] STATUS: CLOSED")
    assert "PMID:12345678" in comment
    assert "@" not in comment


def test_build_graph_only_autocloses_on_live_apply(monkeypatch):
    autoclose_calls = []
    monkeypatch.setattr(B, "load_inputs", lambda: {})
    monkeypatch.setattr(B, "make_plan", lambda inp: {"claims": [], "seed_files": [], "edges": [], "publications": {"11111111": {}}})
    monkeypatch.setattr(B, "apply_plan", lambda tx, plan: {"names": {"seed": 0, "table": 0, "id only": []}})
    monkeypatch.setattr(B, "verify", lambda tx, plan: [("ok", True, "")])
    monkeypatch.setattr(B, "counts", lambda tx: {"total": {"nodes": 0, "edges": 0}})
    monkeypatch.setattr(B, "print_report", lambda *a: None)
    monkeypatch.setattr(B, "_autoclose_graphed_issues", lambda pmids: autoclose_calls.append(pmids))

    class _Tx:
        def commit(self): pass
        def rollback(self): pass

    class _Session:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def begin_transaction(self): return _Tx()

    class _Driver:
        def session(self): return _Session()

    # 1. Scratch port --apply --close-issues -> no autoclose
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7688")
    monkeypatch.delenv("NF1_BUILD_LIVE", raising=False)
    monkeypatch.setattr(B, "connect", lambda: (_Driver(), "bolt://localhost:7688"))
    assert B.main(["--apply", "--close-issues"]) == 0
    assert autoclose_calls == []

    # 2. Live port dry run -> no autoclose
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NF1_BUILD_LIVE", "1")
    monkeypatch.setattr(B, "connect", lambda: (_Driver(), "bolt://localhost:7687"))
    assert B.main([]) == 0
    assert autoclose_calls == []

    # 3. Live port --apply (default) -> no autoclose (decoupled to daily-health CI)
    assert B.main(["--apply"]) == 0
    assert autoclose_calls == []

    # 4. Live port --apply --no-close-issues (backward-compatible no-op) -> no autoclose
    assert B.main(["--apply", "--no-close-issues"]) == 0
    assert autoclose_calls == []

    # 5. Live port --apply --close-issues -> opt-in autoclose of built_pmids
    assert B.main(["--apply", "--close-issues"]) == 0
    assert autoclose_calls == [{"11111111"}]


def test_close_graphed_issues_parallel_deterministic_order_and_error_handling(tmp_path: Path, monkeypatch):
    import threading
    import time

    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    open_issues = []
    built = set()
    for i in range(10):
        num = 101 + i
        pmid = str(20000000 + i)
        built.add(pmid)
        (tmp_path / "claims" / "accepted" / f"C{i + 1:04d}.json").write_text(
            json.dumps({"source_pmid": f"PMID:{pmid}"})
        )
        open_issues.append({"number": num, "title": f"[DIRK] Paper {i} — PMID:{pmid}"})

    monkeypatch.setattr(C, "fetch_open_issues", lambda root=tmp_path, limit=1000: open_issues)

    lock = threading.Lock()
    active = 0
    peak = 0

    def fake_close(number, pmid, accepted_count, commit_sha, root=tmp_path):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        # Sleep longer for lower issue numbers so completion order is reversed vs sorted input
        time.sleep(0.01 * (112 - number))
        with lock:
            active -= 1
        if number in (103, 107):
            raise RuntimeError(f"gh failed for {number}")

    monkeypatch.setattr(C, "close_issue", fake_close)
    res = C.close_graphed_issues(
        root=tmp_path,
        built_pmids=built,
        apply=True,
        commit_sha="abc1234",
        delay=0,
        max_workers=8,
    )
    assert peak >= 2
    assert res["eligible"] == 10
    assert res["closed_count"] == 8
    assert res["closed_issues"] == [101, 102, 104, 105, 106, 108, 109, 110]
    assert [e["number"] for e in res["errors"]] == [103, 107]
    assert all("gh failed" in e["error"] for e in res["errors"])
    assert res["rate_limited"] is False


def test_close_graphed_issues_sequential_pacing_sleeps_between_closes(tmp_path: Path, monkeypatch):
    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    open_issues = []
    built = set()
    for i in range(3):
        num = 201 + i
        pmid = str(30000000 + i)
        built.add(pmid)
        (tmp_path / "claims" / "accepted" / f"C{i + 1:04d}.json").write_text(
            json.dumps({"source_pmid": f"PMID:{pmid}"})
        )
        open_issues.append({"number": num, "title": f"[DIRK] Paper {i} — PMID:{pmid}"})

    monkeypatch.setattr(C, "fetch_open_issues", lambda root=tmp_path, limit=1000: open_issues)

    closed_order: list[int] = []
    sleeps: list[float] = []
    monkeypatch.setattr(C, "close_issue", lambda number, pmid, cnt, sha, root=tmp_path: closed_order.append(number))
    monkeypatch.setattr(C.time, "sleep", lambda secs: sleeps.append(secs))

    res = C.close_graphed_issues(root=tmp_path, built_pmids=built, apply=True, commit_sha="abc1234", delay=1.2)
    assert closed_order == [201, 202, 203]
    assert sleeps == [1.2, 1.2]
    assert res["closed_issues"] == [201, 202, 203]
    assert res["errors"] == []
    assert res["rate_limited"] is False

    # delay=0 executes without sleeping
    closed_order.clear()
    sleeps.clear()
    res_fast = C.close_graphed_issues(root=tmp_path, built_pmids=built, apply=True, commit_sha="abc1234", delay=0)
    assert closed_order == [201, 202, 203]
    assert sleeps == []
    assert res_fast["rate_limited"] is False


def test_close_graphed_issues_rate_limit_stops_immediately(tmp_path: Path, monkeypatch):
    import subprocess

    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    open_issues = []
    built = set()
    for i in range(4):
        num = 301 + i
        pmid = str(40000000 + i)
        built.add(pmid)
        (tmp_path / "claims" / "accepted" / f"C{i + 1:04d}.json").write_text(
            json.dumps({"source_pmid": f"PMID:{pmid}"})
        )
        open_issues.append({"number": num, "title": f"[DIRK] Paper {i} — PMID:{pmid}"})

    monkeypatch.setattr(C, "fetch_open_issues", lambda root=tmp_path, limit=1000: open_issues)

    attempted: list[int] = []
    sleeps: list[float] = []
    monkeypatch.setattr(C.time, "sleep", lambda secs: sleeps.append(secs))

    def fake_close(number, pmid, accepted_count, commit_sha, root=tmp_path):
        attempted.append(number)
        if number == 302:
            raise subprocess.CalledProcessError(
                1,
                ["gh", "issue", "close", str(number)],
                stderr="GraphQL: was submitted too quickly (secondary rate limit)",
            )

    monkeypatch.setattr(C, "close_issue", fake_close)
    res = C.close_graphed_issues(root=tmp_path, built_pmids=built, apply=True, commit_sha="abc1234", delay=1.2)
    assert attempted == [301, 302]
    assert sleeps == [1.2]
    assert res["eligible"] == 4
    assert res["closed_count"] == 1
    assert res["closed_issues"] == [301]
    assert len(res["errors"]) == 1
    assert res["errors"][0]["number"] == 302
    assert "was submitted too quickly" in res["errors"][0]["error"]
    assert res["rate_limited"] is True


def test_rate_limit_detection_and_cli_flags(monkeypatch, capsys):
    for msg in (
        "GraphQL: was submitted too quickly",
        "HTTP 403: You have exceeded a secondary rate limit",
        "triggered an abuse detection mechanism",
        "API rate limit exceeded for user",
    ):
        assert C._is_rate_limit_error(msg) is True
    assert C._is_rate_limit_error("connection reset by peer") is False

    seen: dict = {}

    def fake_close_graphed_issues(**kwargs):
        seen.update(kwargs)
        return {
            "mode": "dry_run",
            "commit_sha": "abc1234",
            "eligible": 0,
            "closed_count": 0,
            "remaining_eligible": 0,
            "closed_issues": [],
            "errors": [],
            "rate_limited": False,
            "candidates": [],
        }

    monkeypatch.setattr(C, "close_graphed_issues", fake_close_graphed_issues)
    rc = C.main(["--delay", "0.5", "--max-workers", "2", "--limit", "250", "--max-close", "50", "--json"])
    assert rc == 0
    assert seen["delay"] == 0.5
    assert seen["max_workers"] == 2
    assert seen["limit"] == 250
    assert seen["max_close"] == 50
    out = json.loads(capsys.readouterr().out)
    assert out["rate_limited"] is False
    assert out["remaining_eligible"] == 0


def test_close_graphed_issues_max_close_caps_and_reports_remaining(tmp_path: Path, monkeypatch):
    (tmp_path / "claims" / "accepted").mkdir(parents=True)
    (tmp_path / "claims" / "pending").mkdir(parents=True)
    open_issues = []
    built = set()
    # Provide unsorted issue numbers to confirm lowest-numbered eligible issues are closed first
    for num, pmid in [
        (505, "50000005"),
        (501, "50000001"),
        (504, "50000004"),
        (502, "50000002"),
        (503, "50000003"),
    ]:
        built.add(pmid)
        (tmp_path / "claims" / "accepted" / f"C{num}.json").write_text(
            json.dumps({"source_pmid": f"PMID:{pmid}"})
        )
        open_issues.append({"number": num, "title": f"[DIRK] Paper {num} — PMID:{pmid}"})

    monkeypatch.setattr(C, "fetch_open_issues", lambda root=tmp_path, limit=1000: open_issues)

    closed_order: list[int] = []
    monkeypatch.setattr(C, "close_issue", lambda number, pmid, cnt, sha, root=tmp_path: closed_order.append(number))
    monkeypatch.setattr(C.time, "sleep", lambda secs: None)

    res = C.close_graphed_issues(
        root=tmp_path,
        built_pmids=built,
        apply=True,
        commit_sha="abc1234",
        delay=0,
        max_close=2,
    )
    assert closed_order == [501, 502]
    assert res["eligible"] == 5
    assert res["closed_count"] == 2
    assert res["remaining_eligible"] == 3
    assert res["closed_issues"] == [501, 502]
    assert res["errors"] == []
    assert res["rate_limited"] is False
