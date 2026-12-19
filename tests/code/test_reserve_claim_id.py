"""Offline tests for local file-locked claim ID reservation (issues #480, #2891).

Covers:
  - scripts/reserve_claim_id.py (format_claim_id, next_claim_id, accept_claim, reject_claim, resurrect_claim)
  - Floor initialization from existing C####+ / R####+ files and resurrected_from
  - Zero Neo4j dependency (session=None and backward-compatible ignored session)
  - Concurrent accept_claim / reject_claim calls across threads and processes (zero collisions, strict monotonicity)

Run:  uv run --extra dev pytest tests/code/test_reserve_claim_id.py -q
"""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent.parent


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rci = _load("reserve_claim_id_script", "scripts/reserve_claim_id.py")


class UnusedSession:
    """Fails if anything tries to execute a Neo4j query."""

    def run(self, *args, **kwargs):
        raise AssertionError("Neo4j session should not be called by local counter")


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for name in ("pending", "secondary", "accepted", "rejected"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(rci, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(rci, "SECONDARY_DIR", tmp_path / "secondary")
    monkeypatch.setattr(rci, "ACCEPTED_DIR", tmp_path / "accepted")
    monkeypatch.setattr(rci, "REJECTED_DIR", tmp_path / "rejected")
    monkeypatch.setattr(rci, "COUNTER_FILE", None)
    return tmp_path


def _put_pending(tree: Path, pid: str, **extra):
    claim = {
        "claim_id": None,
        "pending_id": pid,
        "claim_text": "NF1 loss activates RAS signaling in Schwann cells.",
        "status": "pending",
        "agent_type": "text_mining_agent",
        "curation_history": [{"event": "extracted", "date": "2026-12-11", "agent": "dirk"}],
        **extra,
    }
    (tree / "pending" / f"pending_{pid}.json").write_text(json.dumps(claim))


def _proc_worker(args: tuple[str, str, str]) -> str:
    """Top-level worker for ProcessPoolExecutor so it is picklable."""
    tree_str, op, pid = args
    root = Path(tree_str)
    mod = _load("reserve_claim_id_proc", "scripts/reserve_claim_id.py")
    mod.PENDING_DIR = root / "pending"
    mod.SECONDARY_DIR = root / "secondary"
    mod.ACCEPTED_DIR = root / "accepted"
    mod.REJECTED_DIR = root / "rejected"
    mod.COUNTER_FILE = None
    if op == "accept":
        return mod.accept_claim(pid, curated_by="rey", curation_date="2026-12-19")
    return mod.reject_claim(pid, rejection_class="structural", rejection_reason="dup", rejection_date="2026-12-19")


@pytest.mark.parametrize(
    "prefix, value, expected",
    [
        ("C", 1, "C0001"),
        ("C", 42, "C0042"),
        ("C", 9999, "C9999"),
        ("C", 10000, "C10000"),
        ("C", 10001, "C10001"),
        ("C", 1234567, "C1234567"),
        ("R", 1, "R0001"),
        ("R", 9999, "R9999"),
        ("R", 10000, "R10000"),
        ("R", 1234567, "R1234567"),
    ],
)
def test_format_claim_id_never_truncates(prefix, value, expected):
    assert rci.format_claim_id(prefix, value) == expected


@pytest.mark.parametrize("bad_value", [0, -1, True, False, "10000", None])
def test_invalid_counter_values_raise(bad_value):
    with pytest.raises(ValueError, match="positive integer"):
        rci.format_claim_id("C", bad_value)


def test_counter_path_isolated_in_tmp_tree(tree):
    counter_path, lock_path = rci._resolve_counter_paths()
    assert counter_path.parent == tree
    assert lock_path.parent == tree


def test_next_claim_id_session_none_and_ignored_legacy_session(tree, monkeypatch):
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    assert rci.next_claim_id() == "C0001"
    assert rci.next_claim_id(None) == "C0002"
    assert rci.next_claim_id(UnusedSession()) == "C0003"


def test_floor_initializes_from_existing_files_and_resurrected_from(tree):
    (tree / "accepted" / "C0041.json").write_text("{}")
    (tree / "rejected" / "R0012.json").write_text("{}")
    _put_pending(tree, "aaaa0001", resurrected_from="R0099")
    _put_pending(tree, "aaaa0002")

    cid = rci.accept_claim("aaaa0001", curated_by="rey", curation_date="2026-12-19")
    rid = rci.reject_claim("aaaa0002", rejection_class="structural", rejection_reason="test", rejection_date="2026-12-19")
    assert cid == "C0042"
    assert rid == "R0100"

    # Deleting the counter file never causes IDs to go backwards.
    counter_path, _ = rci._resolve_counter_paths()
    counter_path.unlink()
    assert rci.next_claim_id() == "C0043"


def test_accept_reject_and_resurrect_across_10000_boundary(tree):
    (tree / "accepted" / "C9998.json").write_text("{}")
    (tree / "rejected" / "R9999.json").write_text("{}")
    _put_pending(tree, "00000001")
    _put_pending(tree, "00000002")
    _put_pending(tree, "00000003")

    cid1 = rci.accept_claim("00000001", curated_by="rey", curation_date="2026-12-11")
    cid2 = rci.accept_claim("00000002", None, curated_by="rey", curation_date="2026-12-11")
    assert (cid1, cid2) == ("C9999", "C10000")
    assert (tree / "accepted" / "C9999.json").exists()
    assert (tree / "accepted" / "C10000.json").exists()
    assert json.loads((tree / "accepted" / "C10000.json").read_text())["claim_id"] == "C10000"

    # Positional rejection_class without session is also supported.
    rid = rci.reject_claim("00000003", "structural", "needs regrounding", rejection_date="2026-12-11")
    assert rid == "R10000"
    assert (tree / "rejected" / "R10000.json").exists()

    new_pid = rci.resurrect_claim("R10000", "PMID:32187457 provides the missing primary data", resurrection_date="2026-12-11")
    resurrected = json.loads((tree / "pending" / f"pending_{new_pid}.json").read_text())
    assert resurrected["resurrected_from"] == "R10000"
    assert resurrected["claim_id"] is None


def test_corrupt_counter_file_raises_value_error(tree):
    counter_path, _ = rci._resolve_counter_paths()
    counter_path.write_text(json.dumps({"claim_id": -5, "rejection_id": 0}))
    with pytest.raises(ValueError, match="non-negative integer"):
        rci.next_claim_id()


def test_concurrent_threads_no_collisions_and_monotonic(tree):
    (tree / "accepted" / "C0100.json").write_text("{}")
    (tree / "rejected" / "R0050.json").write_text("{}")
    accept_pids = [f"a{i:07x}" for i in range(16)]
    reject_pids = [f"b{i:07x}" for i in range(16)]
    for pid in accept_pids + reject_pids:
        _put_pending(tree, pid)

    def _run(task: tuple[str, str]) -> str:
        op, pid = task
        if op == "accept":
            return rci.accept_claim(pid, curated_by="rey", curation_date="2026-12-19")
        return rci.reject_claim(pid, rejection_class="biological", rejection_reason="weak", rejection_date="2026-12-19")

    tasks = [("accept", p) for p in accept_pids] + [("reject", p) for p in reject_pids]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_run, tasks))

    cids = sorted(int(x[1:]) for x in results if x.startswith("C"))
    rids = sorted(int(x[1:]) for x in results if x.startswith("R"))
    assert cids == list(range(101, 117))
    assert rids == list(range(51, 67))
    assert len(list((tree / "accepted").glob("C*.json"))) == 17  # seed C0100 + 16 accepted
    assert len(list((tree / "rejected").glob("R*.json"))) == 17  # seed R0050 + 16 rejected
    assert not list((tree / "pending").glob("*"))


def test_concurrent_processes_flock_no_collisions(tree):
    (tree / "accepted" / "C0200.json").write_text("{}")
    (tree / "rejected" / "R0020.json").write_text("{}")
    accept_pids = [f"c{i:07x}" for i in range(8)]
    reject_pids = [f"d{i:07x}" for i in range(8)]
    for pid in accept_pids + reject_pids:
        _put_pending(tree, pid)

    tasks = [(str(tree), "accept", p) for p in accept_pids] + [(str(tree), "reject", p) for p in reject_pids]
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_proc_worker, tasks))

    cids = sorted(int(x[1:]) for x in results if x.startswith("C"))
    rids = sorted(int(x[1:]) for x in results if x.startswith("R"))
    assert cids == list(range(201, 209))
    assert rids == list(range(21, 29))
    assert not list((tree / "pending").glob("*"))
