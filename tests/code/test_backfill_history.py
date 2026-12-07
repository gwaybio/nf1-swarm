"""backfill_history: events only from real data, a git date only where approved, never an invented date. Offline."""
import copy

import pytest
from backfill_support import load_script

bh = load_script("backfill_history")
BASE = {"claim_id": "C0001", "status": "accepted", "extracted_by": "dirk", "extraction_date": "2026-11-17",
        "verified_by": None, "curated_by": "rey", "curation_date": "2026-11-18", "evidence_strength": 3}


def run(claim, git=None):
    return bh.transform(copy.deepcopy(claim), {"path": "claims/rejected/R0001.json", "git_event": lambda p: git})


def test_an_accepted_claim_gets_extracted_and_accepted_events_and_loses_the_old_fields():
    c, notes = run(BASE)
    assert c["curation_history"] == [{"event": "extracted", "date": "2026-11-17", "agent": "dirk"},
                                     {"event": "accepted", "date": "2026-11-18", "agent": "rey"}]
    assert c["agent_type"] == "text_mining_agent" and notes == []
    assert not set(bh.RETIRED) & set(c) and c["evidence_strength"] == 3


def test_a_pending_claim_has_only_the_extracted_event():
    c, notes = run({**BASE, "status": "pending", "curated_by": None, "curation_date": None})
    assert [e["event"] for e in c["curation_history"]] == ["extracted"] and notes == []


def test_a_pending_claim_with_curation_values_reports_them_before_dropping_them():
    c, notes = run({**BASE, "status": "pending"})
    assert [e["event"] for e in c["curation_history"]] == ["extracted"]
    assert len(notes) == 1 and "'rey'" in notes[0]["message"] and "2026-11-18" in notes[0]["message"]


def test_a_rejected_claim_with_a_curation_date_moves_class_and_reason_onto_the_event():
    c, notes = run({**BASE, "status": "rejected", "rejection_class": "structural", "rejection_reason": "bad CURIE"})
    assert c["curation_history"][-1] == {"event": "rejected", "date": "2026-11-18", "agent": "rey", "reason": "bad CURIE",
                                         "rejection_class": "structural"}
    assert "rejection_class" not in c and "rejection_reason" not in c and notes == []


def test_a_rejected_claim_with_no_date_takes_the_git_commit_and_says_so_in_the_reason():
    c, notes = run({**BASE, "status": "rejected", "curated_by": None, "curation_date": None,
                    "rejection_class": "structural", "rejection_reason": "from a review"}, git=("c4f7ff2", "2026-11-27", "rey"))
    assert c["curation_history"][-1] == {"event": "rejected", "date": "2026-11-27", "agent": "rey", "rejection_class": "structural",
                                         "reason": "from a review [date and agent from git commit c4f7ff2]"}
    assert notes == []


def test_a_rejected_claim_with_no_date_and_no_usable_commit_gets_no_event_and_is_reported():
    base = {**BASE, "status": "rejected", "curated_by": None, "curation_date": None, "rejection_class": "structural"}
    for git in (None, ("abc1234", "2026-11-27", "someone-else")):
        c, notes = run(base, git=git)
        assert [e["event"] for e in c["curation_history"]] == ["extracted"]
        assert len(notes) == 1 and "no rejected event" in notes[0]["message"]


def test_a_verified_event_needs_both_the_agent_and_the_date():
    c, notes = run({**BASE, "verified_by": "archie", "verification_date": "2026-11-17"})
    assert [e["event"] for e in c["curation_history"]] == ["extracted", "verified", "accepted"]
    c, notes = run({**BASE, "verified_by": "archie"})
    assert [e["event"] for e in c["curation_history"]] == ["extracted", "accepted"] and "verified" in notes[0]["message"]


def test_no_extraction_data_means_no_extracted_event_and_a_report():
    c, notes = run({**BASE, "extraction_date": None})
    assert [e["event"] for e in c["curation_history"]] == ["accepted"] and "no extracted event" in notes[0]["message"]


def test_no_grounded_event_is_ever_built():
    c, _ = run({**BASE, "notes": "Grounded by Otto 2026-11-17"})
    assert "grounded" not in {e["event"] for e in c["curation_history"]}


@pytest.mark.parametrize("status", ["accepted", "pending", "rejected"])
def test_the_history_satisfies_the_validators_history_rule(status):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scientific-governance" / "claim-validation-harness"))
    import claim_validator as cv
    _, contract, _, _ = cv.load_specs()
    extra = {"rejection_class": "structural", "rejection_reason": "x"} if status == "rejected" else {}
    c, _ = run({**BASE, "status": status, **extra}, git=("abc1234", "2026-11-27", "rey"))
    assert cv.validate_curation_history(c, contract) == []
