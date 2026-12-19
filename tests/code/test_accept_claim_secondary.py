"""accept_claim() refuses a source_tier "secondary" claim (claim_contract.yaml v2.2).

Run:  uv run --extra dev pytest tests/code/test_accept_claim_secondary.py -q
Self-contained: a tmp claims tree and a fake Neo4j session; nothing real is touched.
"""
import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "reserve_claim_id", Path(__file__).parent.parent.parent / "scripts" / "reserve_claim_id.py")
assert _SPEC is not None and _SPEC.loader is not None
rci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rci)


class FakeSession:
    """Stands in for a neo4j Session: returns counter value 42 and records every counter request."""

    def __init__(self, value=42):
        self.value = value
        self.calls = []

    def run(self, query, **params):
        self.calls.append(params)
        val = self.value

        class Result:
            def single(self_inner):
                return {"value": val}
        return Result()


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for name in ("pending", "secondary", "accepted", "rejected"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(rci, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(rci, "SECONDARY_DIR", tmp_path / "secondary")
    monkeypatch.setattr(rci, "ACCEPTED_DIR", tmp_path / "accepted")
    monkeypatch.setattr(rci, "REJECTED_DIR", tmp_path / "rejected")
    return tmp_path


def put(tree, pid, **fields):
    claim = {"claim_id": None, "pending_id": pid, "claim_text": "x", "status": "pending", **fields}
    path = tree / "pending" / f"pending_{pid}.json"
    path.write_text(json.dumps(claim))
    return path


def test_accept_claim_refuses_a_secondary_claim_and_leaves_everything_as_it_was(tree):
    path = put(tree, "aaaaaaaa", source_tier="secondary", cited_pmids=["PMID:32187457"])
    before = path.read_text()
    session = FakeSession()
    with pytest.raises(ValueError, match="source_tier is 'secondary'"):
        rci.accept_claim("aaaaaaaa", session, curated_by="rey", curation_date="2026-11-29")
    assert path.read_text() == before                      # file restored, unchanged
    assert not list((tree / "pending").glob("*.lock"))     # no lock left behind
    assert not list((tree / "accepted").iterdir())         # nothing accepted
    assert session.calls == []                             # no C#### consumed


@pytest.mark.parametrize("fields", [{}, {"source_tier": "primary"}, {"source_tier": "primary", "cited_pmids": []}])
def test_accept_claim_still_accepts_primary_and_untiered_claims(tree, fields):
    put(tree, "bbbbbbbb", **fields)
    cid = rci.accept_claim("bbbbbbbb", FakeSession(), curated_by="rey", curation_date="2026-11-29")
    assert cid == "C0042"
    out = json.loads((tree / "accepted" / "C0042.json").read_text())
    assert out["status"] == "accepted" and out["claim_id"] == "C0042"
    assert not (tree / "pending" / "pending_bbbbbbbb.json").exists()


def test_a_secondary_claim_can_still_be_rejected(tree):
    put(tree, "cccccccc", source_tier="secondary", cited_pmids=["PMID:32187457"])
    rid = rci.reject_claim("cccccccc", FakeSession(), "structural", "cannot trace the citation")
    assert (tree / "rejected" / f"{rid}.json").exists()


def test_secondary_folder_claim_refused_by_accept_and_rejectable(tree):
    claim = {"claim_id": None, "pending_id": "dddddddd", "claim_text": "x", "status": "pending",
             "source_tier": "secondary", "cited_pmids": ["PMID:32187457"]}
    path = tree / "secondary" / "pending_dddddddd.json"
    path.write_text(json.dumps(claim))
    with pytest.raises(ValueError, match="source_tier is 'secondary'"):
        rci.accept_claim("dddddddd", FakeSession(), curated_by="rey", curation_date="2026-12-18")
    assert path.exists()
    rid = rci.reject_claim("dddddddd", FakeSession(), "structural", "superseded")
    assert (tree / "rejected" / f"{rid}.json").exists()
    assert not path.exists()
