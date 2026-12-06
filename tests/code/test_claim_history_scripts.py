"""accept_claim, reject_claim and resurrect_claim write the curation_history events of DESIGN.md A4.

Run:  uv run --extra dev pytest tests/code/test_claim_history_scripts.py -q
Self-contained: a tmp claims tree and a fake Neo4j session.
"""
import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "reserve_claim_id", Path(__file__).parent.parent.parent / "scripts" / "reserve_claim_id.py")
rci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rci)

EXTRACTED = {"event": "extracted", "date": "2026-12-01", "agent": "dirk"}


class FakeSession:
    def __init__(self, cid="C0042"):
        self.cid = cid

    def run(self, query, **params):
        cid = self.cid

        class Result:
            def single(self_inner):
                return {"id": cid}
        return Result()


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for name in ("pending", "accepted", "rejected"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(rci, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(rci, "ACCEPTED_DIR", tmp_path / "accepted")
    monkeypatch.setattr(rci, "REJECTED_DIR", tmp_path / "rejected")
    return tmp_path


def put(tree, pid, **fields):
    claim = {"claim_id": None, "pending_id": pid, "claim_text": "x", "status": "pending",
             "agent_type": "text_mining_agent", "curation_history": [dict(EXTRACTED)], **fields}
    (tree / "pending" / f"pending_{pid}.json").write_text(json.dumps(claim))


def test_accepting_appends_an_accepted_event_and_writes_no_by_or_date_fields(tree):
    put(tree, "aaaaaaaa")
    cid = rci.accept_claim("aaaaaaaa", FakeSession(), curated_by="rey", curation_date="2026-12-02")
    out = json.loads((tree / "accepted" / f"{cid}.json").read_text())
    assert out["curation_history"] == [EXTRACTED, {"event": "accepted", "date": "2026-12-02", "agent": "rey"}]
    assert out["status"] == "accepted" and out["agent_type"] == "text_mining_agent"
    assert not {"curated_by", "curation_date", "extracted_by", "extraction_date"} & set(out)


def test_a_human_acceptor_makes_the_agent_type_manual_validation(tree):
    put(tree, "bbbbbbbb")
    cid = rci.accept_claim("bbbbbbbb", FakeSession(), curated_by="human", curation_date="2026-12-02")
    out = json.loads((tree / "accepted" / f"{cid}.json").read_text())
    assert out["agent_type"] == "manual_validation_of_automated_agent"


def test_a_claim_a_person_wrote_stays_manual_agent(tree):
    put(tree, "cccccccc", agent_type="manual_agent")
    cid = rci.accept_claim("cccccccc", FakeSession(), curated_by="human", curation_date="2026-12-02")
    assert json.loads((tree / "accepted" / f"{cid}.json").read_text())["agent_type"] == "manual_agent"


def test_rejecting_appends_a_rejected_event_with_the_class(tree):
    put(tree, "dddddddd")
    rid = rci.reject_claim("dddddddd", FakeSession("R0007"), "structural", "bad CURIE", rejection_date="2026-12-03")
    out = json.loads((tree / "rejected" / f"{rid}.json").read_text())
    assert out["curation_history"][-1] == {"event": "rejected", "date": "2026-12-03", "agent": "rey",
                                           "rejection_class": "structural", "reason": "bad CURIE"}
    assert out["status"] == "rejected"
    assert "rejection_class" not in out and "rejection_reason" not in out      # the event is their only home


def test_rejecting_without_a_date_uses_today(tree):
    put(tree, "eeeeeeee")
    rid = rci.reject_claim("eeeeeeee", FakeSession("R0008"), "biological")
    event = json.loads((tree / "rejected" / f"{rid}.json").read_text())["curation_history"][-1]
    assert event["date"] == rci.date.today().isoformat()


def test_resurrecting_keeps_the_history_and_adds_a_reason(tree):
    put(tree, "ffffffff")
    rid = rci.reject_claim("ffffffff", FakeSession("R0009"), "structural", "x", rejection_date="2026-12-03")
    pid = rci.resurrect_claim(rid, "PMID:34567890 reports the missing control", resurrection_date="2026-12-04")
    out = json.loads((tree / "pending" / f"pending_{pid}.json").read_text())
    assert [e["event"] for e in out["curation_history"]] == ["extracted", "rejected", "resurrected"]
    assert out["curation_history"][-1] == {"event": "resurrected", "date": "2026-12-04", "agent": "rey",
                                           "reason": "PMID:34567890 reports the missing control"}
    assert out["status"] == "pending" and out["resurrected_from"] == rid
    assert out["curation_history"][1]["rejection_class"] == "structural"       # the history keeps the rejection
    assert not {"curated_by", "curation_date"} & set(out)


@pytest.mark.parametrize("reason", ["", "  ", None])
def test_resurrecting_needs_a_reason_and_changes_nothing(tree, reason):
    put(tree, "99999999")
    rid = rci.reject_claim("99999999", FakeSession("R0010"), "structural")
    with pytest.raises(ValueError, match="needs a reason"):
        rci.resurrect_claim(rid, reason)
    assert (tree / "rejected" / f"{rid}.json").exists() and not list((tree / "pending").glob("*.json"))


def test_the_written_files_pass_the_claim_validator_history_check(tree):
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scientific-governance" / "claim-validation-harness"))
    import claim_validator as cv
    _, contract, _, _ = cv.load_specs()
    put(tree, "11111111")
    cid = rci.accept_claim("11111111", FakeSession(), curated_by="rey", curation_date="2026-12-02")
    claim = json.loads((tree / "accepted" / f"{cid}.json").read_text())
    assert cv.validate_curation_history(claim, contract) == []
    put(tree, "22222222")
    rid = rci.reject_claim("22222222", FakeSession("R0011"), "structural", "x", rejection_date="2026-12-03")
    assert cv.validate_curation_history(json.loads((tree / "rejected" / f"{rid}.json").read_text()), contract) == []
