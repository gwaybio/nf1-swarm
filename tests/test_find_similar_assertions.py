"""The finder nominates pairs to read. It does not decide that two Assertions are the same."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from find_similar_assertions import similar


def assertion(key, statement, scope, *claims):
    return {"id": key, "statement": statement, "scope": scope, "claims": list(claims)}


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
