"""Offline regression tests for sequential claim ID formatting past 4 digits (issue #480).

Covers both:
  - scripts/reserve_claim_id.py (format_claim_id, _next_neo4j_counter, accept_claim, reject_claim, resurrect_claim)
  - knowledge_graph/queries/reserve_claim_id.py (next_claim_id)

Run:  uv run pytest tests/code/test_reserve_claim_id.py -q
"""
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
kg_rci = _load("reserve_claim_id_query", "knowledge_graph/queries/reserve_claim_id.py")


class CounterSession:
    """Fake Neo4j session backed by an in-memory integer counter."""

    def __init__(self, start_value: int | None):
        self.value = start_value
        self.queries: list[tuple[str, dict]] = []

    def run(self, query: str, **params):
        self.queries.append((query, params))
        if self.value is None:
            record = None
        else:
            if isinstance(self.value, int) and not isinstance(self.value, bool):
                self.value += 1
            record = {"value": self.value}

        class Result:
            def single(self_inner):
                return record

        return Result()


class FixedRecordSession:
    """Fake Neo4j session returning an arbitrary record value without incrementing."""

    def __init__(self, record):
        self.record = record
        self.queries: list[tuple[str, dict]] = []

    def run(self, query: str, **params):
        self.queries.append((query, params))
        rec = self.record

        class Result:
            def single(self_inner):
                return rec

        return Result()


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for name in ("pending", "accepted", "rejected"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(rci, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(rci, "ACCEPTED_DIR", tmp_path / "accepted")
    monkeypatch.setattr(rci, "REJECTED_DIR", tmp_path / "rejected")
    return tmp_path


def _put_pending(tree: Path, pid: str):
    claim = {
        "claim_id": None,
        "pending_id": pid,
        "claim_text": "NF1 loss activates RAS signaling in Schwann cells.",
        "status": "pending",
        "agent_type": "text_mining_agent",
        "curation_history": [{"event": "extracted", "date": "2026-12-11", "agent": "dirk"}],
    }
    (tree / "pending" / f"pending_{pid}.json").write_text(json.dumps(claim))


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
def test_format_claim_id_and_neo4j_counter_never_truncate(prefix, value, expected):
    assert rci.format_claim_id(prefix, value) == expected

    session = CounterSession(start_value=value - 1)
    counter_name = "claim_id" if prefix == "C" else "rejection_id"
    got = rci._next_neo4j_counter(session, counter_name, prefix)
    assert got == expected
    assert len(session.queries) == 1
    query, params = session.queries[0]
    assert "right(" not in query.lower()
    assert "RETURN c.value AS value" in query
    assert params == {"name": counter_name}


@pytest.mark.parametrize(
    "start_value, expected",
    [
        (0, "C0001"),
        (9998, "C9999"),
        (9999, "C10000"),
        (10000, "C10001"),
        (1234566, "C1234567"),
    ],
)
def test_kg_query_next_claim_id_never_truncates(start_value, expected):
    session = CounterSession(start_value=start_value)
    got = kg_rci.next_claim_id(session)
    assert got == expected
    assert len(session.queries) == 1
    query, _ = session.queries[0]
    assert "right(" not in query.lower()
    assert "RETURN c.value AS value" in query


def test_accept_reject_and_resurrect_across_10000_boundary(tree):
    _put_pending(tree, "00000001")
    _put_pending(tree, "00000002")
    _put_pending(tree, "00000003")

    claim_session = CounterSession(start_value=9998)
    cid1 = rci.accept_claim("00000001", claim_session, curated_by="rey", curation_date="2026-12-11")
    cid2 = rci.accept_claim("00000002", claim_session, curated_by="rey", curation_date="2026-12-11")
    assert (cid1, cid2) == ("C9999", "C10000")
    assert (tree / "accepted" / "C9999.json").exists()
    assert (tree / "accepted" / "C10000.json").exists()
    assert json.loads((tree / "accepted" / "C10000.json").read_text())["claim_id"] == "C10000"

    rej_session = CounterSession(start_value=9999)
    rid = rci.reject_claim("00000003", rej_session, "structural", "needs regrounding", rejection_date="2026-12-11")
    assert rid == "R10000"
    assert (tree / "rejected" / "R10000.json").exists()

    new_pid = rci.resurrect_claim("R10000", "PMID:32187457 provides the missing primary data", resurrection_date="2026-12-11")
    resurrected = json.loads((tree / "pending" / f"pending_{new_pid}.json").read_text())
    assert resurrected["resurrected_from"] == "R10000"
    assert resurrected["claim_id"] is None


@pytest.mark.parametrize("bad_value", [0, -1, True, False, "10000", None])
def test_invalid_counter_values_raise(bad_value):
    with pytest.raises(ValueError, match="positive integer"):
        rci.format_claim_id("C", bad_value)
    with pytest.raises(ValueError, match="positive integer"):
        rci._next_neo4j_counter(FixedRecordSession({"value": bad_value}), "claim_id", "C")
    with pytest.raises(ValueError, match="positive integer"):
        kg_rci.next_claim_id(FixedRecordSession({"value": bad_value}))


def test_missing_counter_raises_runtime_error():
    with pytest.raises(RuntimeError, match="not found in Neo4j"):
        rci._next_neo4j_counter(FixedRecordSession(None), "claim_id", "C")
    with pytest.raises(RuntimeError, match="not found in Neo4j"):
        kg_rci.next_claim_id(FixedRecordSession(None))
