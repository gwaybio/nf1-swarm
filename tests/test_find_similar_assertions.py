"""The finder nominates pairs to read. It does not decide that two Assertions are the same."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
from find_similar_assertions import load_records, normalize_record, similar  # noqa: E402


def assertion(key, statement, scope, *claims):
    return {"id": key, "statement": statement, "scope": scope, "claims": list(claims)}


def assertion_v1(aid, statement, scope, *claim_ids):
    return {
        "schema_version": "1.0.0",
        "assertion_id": aid,
        "status": "accepted" if aid.startswith("A") else "pending",
        "question": "Test question?",
        "statement": statement,
        "scope": scope,
        "verdict": "supported" if claim_ids else "insufficient",
        "independent_study_count": len(claim_ids),
        "argument": [
            {"claim_id": cid, "role": "supports", "contribution": f"Contribution of {cid}."}
            for cid in claim_ids
        ],
    }


A = assertion("a", "Poor reliability limits what the null result can rule out", "children, 16 weeks", "C1", "C2")
REWORDED = assertion("b", "The null result can rule out little because reliability is poor", "children, 16 weeks", "C8", "C9")
SAME_CLAIMS = assertion("c", "Enrolment favoured older participants", "one trial", "C1", "C2", "C3")
UNRELATED = assertion("d", "Bone healing improved in mice", "tibial fracture model", "C5", "C6")


def pairs(*records):
    return [p["ids"] for p in similar(list(records))]


def test_finds_same_conclusion_from_different_claims():
    assert pairs(A, REWORDED) == [["a", "b"]]


def test_finds_shared_claims_behind_different_wording():
    found = similar([A, SAME_CLAIMS])
    assert found[0]["shared_claims"] == ["C1", "C2"]


def test_leaves_unrelated_assertions_alone_and_ignores_input_order():
    assert pairs(A, UNRELATED) == []
    assert similar([A, REWORDED, SAME_CLAIMS]) == similar([SAME_CLAIMS, REWORDED, A])


def test_repeated_id_is_an_error():
    with pytest.raises(ValueError, match="repeated"):
        similar([A, A])


def test_v1_assertion_schema_objects_and_single_files(tmp_path: Path):
    """Single Assertion v1.0.0 JSON files (and directories) work without TypeError."""
    a1 = assertion_v1("A0001", "Selumetinib reduces plexiform neurofibroma pain in NF1", "children and adults", "C0013", "C5761")
    p1 = assertion_v1("pending_deadbeef", "Selumetinib decreases plexiform neurofibroma pain in NF1", "children and adults", "C0013", "C9999")
    insuff = assertion_v1("A0002", "Insufficient evidence for EV RNA biomarkers in MPNST", "human NF1 cohorts")

    accepted_dir = tmp_path / "accepted"
    (accepted_dir / "supported").mkdir(parents=True)
    (accepted_dir / "insufficient").mkdir(parents=True)
    (accepted_dir / "supported" / "A0001.json").write_text(json.dumps(a1), encoding="utf-8")
    (accepted_dir / "insufficient" / "A0002.json").write_text(json.dumps(insuff), encoding="utf-8")
    pending_file = tmp_path / "pending_deadbeef.json"
    pending_file.write_text(json.dumps(p1), encoding="utf-8")

    # Programmatic API with raw v1.0.0 dicts
    found = similar([a1, p1, insuff])
    assert len(found) == 1
    assert found[0]["ids"] == ["A0001", "pending_deadbeef"]
    assert found[0]["shared_claims"] == ["C0013"]

    # File + directory loader
    loaded = load_records([pending_file, accepted_dir])
    assert {r["id"] for r in loaded} == {"A0001", "A0002", "pending_deadbeef"}
    assert similar(loaded) == found

    # Draft without assertion_id falls back to filename stem
    draft = dict(p1)
    draft.pop("assertion_id")
    draft_file = tmp_path / "draft_q1.json"
    draft_file.write_text(json.dumps(draft), encoding="utf-8")
    assert load_records([draft_file])[0]["id"] == "draft_q1"


def test_cli_runs_on_repo_accepted_assertions():
    accepted_dir = REPO_ROOT / "assertions" / "accepted"
    accepted = sorted(accepted_dir.rglob("A*.json"))
    if not accepted:
        pytest.skip("No accepted assertions present in repo")
    res = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "find_similar_assertions.py"), str(accepted_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    parsed = json.loads(res.stdout)
    assert isinstance(parsed, list)


def test_normalize_record_rejects_malformed_inputs():
    with pytest.raises(TypeError):
        normalize_record("not-a-dict")
    with pytest.raises(KeyError):
        normalize_record({"statement": "x", "scope": "y", "argument": []})
    with pytest.raises(KeyError):
        normalize_record({"assertion_id": "A0001", "statement": "x", "scope": "y"})
