"""Phase 1 of the outcome-representation rollout: graph_representation. The predicate says what the paper
found, evidence_strength stays a property of the claim: no predicate is chosen by strength.

Run:  uv run --extra dev pytest scientific-governance -q
Covers claims/schema.json (graph_representation) and claim_validator.py
(validate_graph_representation). Offline.
"""
import copy
import json
from pathlib import Path

import pytest

import claim_validator as cv  # pytest puts this directory on sys.path

REPO = Path(__file__).parent.parent.parent
SCHEMA, CONTRACT, RUBRIC, EDGES = cv.load_specs()
ACCEPTED = json.loads((REPO / "claims/accepted/C0001.json").read_text())
# A grounded pending claim built from accepted C0001, not read from claims/pending/: claims in that
# folder move to accepted/rejected, which must not break these tests.
def _pending_from_accepted(accepted):
    return {**accepted, "status": "pending", "claim_id": None, "pending_id": "035270cb"}
PENDING = _pending_from_accepted(ACCEPTED)
NODES = [{"label": "NF1", "identifier": "HGNC:7765"}]
SPRINT = ["C0009", "C0010", "C0011", "C0013", "C0014", "C0015", "C0016", "C0017", "C0018"]
CLAIM_ONLY = [c for c in SPRINT if c not in ("C0009", "C0010")]   # phase 2 (#137)


def run(claim, tmp_path, contract=None):
    p = tmp_path / "claim.json"
    p.write_text(json.dumps(claim))
    return cv.validate_file(p, SCHEMA, contract or CONTRACT, RUBRIC, EDGES)


def errors(msgs):
    return [m for m in msgs if not m.startswith("WARN:")]


def warns(msgs):
    return [m for m in msgs if m.startswith("WARN:")]


def only(claim, fn, contract=None):
    return fn(claim, contract or CONTRACT)


def claim_only(base=ACCEPTED, **kw):
    c = copy.deepcopy(base)
    c.update({"semantic_triple": None, "graph_representation": "claim_only", "related_nodes": copy.deepcopy(NODES)})
    c.update(kw)
    return c


# ============================================================================ schema
def test_the_schema_declares_graph_representation_as_optional_with_the_contract_enum():
    prop = SCHEMA["properties"]["graph_representation"]
    assert prop["enum"] == CONTRACT["claim_only"]["enum"] == ["direct_edge", "claim_only"]
    assert prop["default"] == CONTRACT["claim_only"]["default"] == "direct_edge"
    assert "graph_representation" not in SCHEMA["required"]


@pytest.mark.parametrize("bad", ["Claim_only", "edge", "", None, True, ["claim_only"]])
def test_an_invalid_graph_representation_is_a_schema_error(tmp_path, bad):
    ok, msgs = run({**ACCEPTED, "graph_representation": bad}, tmp_path)
    assert not ok and any(m.startswith("Schema:") for m in msgs), msgs


# ============================================================ graph_representation rules
def test_a_claim_without_graph_representation_and_with_a_triple_is_unchanged(tmp_path):
    assert ACCEPTED["semantic_triple"] and "graph_representation" not in ACCEPTED
    ok, msgs = run(ACCEPTED, tmp_path)
    assert ok, msgs
    assert only(ACCEPTED, cv.validate_graph_representation) == []


@pytest.mark.parametrize("mode", [None, "direct_edge"])
def test_a_non_null_triple_with_absent_or_direct_edge_passes(mode):
    c = {**ACCEPTED, **({"graph_representation": mode} if mode else {})}
    assert only(c, cv.validate_graph_representation) == []


def test_a_well_formed_claim_only_claim_passes(tmp_path):
    ok, msgs = run(claim_only(), tmp_path)
    assert ok, msgs
    assert only(claim_only(), cv.validate_graph_representation) == []


def test_claim_only_with_a_non_null_triple_fails():
    c = claim_only(semantic_triple=ACCEPTED["semantic_triple"])
    msgs = only(c, cv.validate_graph_representation)
    assert len(msgs) == 1 and "requires semantic_triple to be null" in msgs[0]


@pytest.mark.parametrize("nodes", [[], None])
def test_claim_only_with_empty_or_missing_related_nodes_fails(nodes):
    c = claim_only()
    if nodes is None:
        del c["related_nodes"]
    else:
        c["related_nodes"] = nodes
    msgs = only(c, cv.validate_graph_representation)
    assert len(msgs) == 1 and "non-empty related_nodes" in msgs[0]


def test_claim_only_reports_both_problems_together():
    msgs = only(claim_only(semantic_triple=ACCEPTED["semantic_triple"], related_nodes=[]), cv.validate_graph_representation)
    assert len(msgs) == 2


@pytest.mark.parametrize("extra", [{}, {"graph_representation": "direct_edge"}])
def test_an_accepted_null_triple_claim_without_claim_only_fails(extra):
    c = {**ACCEPTED, "semantic_triple": None, **extra}
    msgs = only(c, cv.validate_graph_representation)
    assert len(msgs) == 1 and "must set graph_representation to claim_only" in msgs[0]


def test_an_accepted_claim_with_no_semantic_triple_key_is_treated_as_null():
    c = {k: v for k, v in ACCEPTED.items() if k != "semantic_triple"}
    assert len(only(c, cv.validate_graph_representation)) == 1


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_pending_and_rejected_null_triple_claims_are_exempt(status, tmp_path):
    c = {**PENDING, "status": status, "semantic_triple": None}
    assert only(c, cv.validate_graph_representation) == []


def test_the_end_to_end_validator_reports_the_failure_for_an_accepted_null_triple_claim(tmp_path):
    ok, msgs = run({**ACCEPTED, "semantic_triple": None}, tmp_path)
    assert not ok and any("claim_only" in m for m in errors(msgs)), msgs


def test_the_field_name_and_allowed_value_come_from_the_contract():
    contract = copy.deepcopy(CONTRACT)
    contract["claim_only"]["field"] = "graph_mode"
    assert only({**ACCEPTED, "semantic_triple": None}, cv.validate_graph_representation, contract)[0].count("graph_mode") == 1


@pytest.mark.parametrize("bad", [None, {}, {"field": "graph_representation"}, {"field": "graph_representation", "enum": ["direct_edge"]}])
def test_a_contract_without_a_usable_claim_only_block_is_a_spec_error_when_it_is_needed(bad):
    contract = {k: v for k, v in CONTRACT.items() if k != "claim_only"}
    if bad is not None:
        contract["claim_only"] = bad
    with pytest.raises(cv.SpecError):
        cv.validate_graph_representation({**ACCEPTED, "semantic_triple": None}, contract)
    with pytest.raises(cv.SpecError):
        cv.validate_graph_representation(claim_only(), contract)
    # not needed: an ordinary claim never reads the block
    assert cv.validate_graph_representation(ACCEPTED, contract) == []


def test_sprint_claim_only_claims_have_a_null_triple_and_every_null_triple_is_claim_only():
    """The phase 2 split (#137) and the claim-only rule, without a snapshot of which claims.

    The old test pinned the exact set of null-triple claims, so every newly accepted
    claim-only claim (C0031 in #149, C0036 the Legius criteria) broke CI. The property is:
    the SPRINT outcome claims other than C0009/C0010 are claim-only, C0009/C0010 keep a
    triple, and any accepted claim with no triple carries related_nodes (the claim_only rule).
    """
    accepted = {f.stem: json.loads(f.read_text()) for f in sorted((REPO / "claims" / "accepted").glob("*.json"))}
    assert accepted
    nulls = {cid for cid, c in accepted.items() if c.get("semantic_triple") is None}
    assert set(CLAIM_ONLY) <= nulls, sorted(set(CLAIM_ONLY) - nulls)
    assert not nulls & {"C0009", "C0010"}, "C0009/C0010 keep their triple"
    no_related = sorted(cid for cid in nulls if not accepted[cid].get("related_nodes"))
    assert not no_related, f"claim-only claims need related_nodes: {no_related}"


# ============================================================== no strength-based predicate
def treats(strength, status="accepted"):
    c = copy.deepcopy(ACCEPTED)
    c["status"] = status
    c["evidence_strength"] = strength
    c["semantic_triple"] = {**c["semantic_triple"], "predicate": "TREATS"}
    return c


def test_the_contract_and_edge_constraints_carry_no_strength_gate_on_a_predicate():
    assert "treats_strength_threshold" not in CONTRACT
    assert "IN_CLINICAL_TRIALS_FOR" not in EDGES["edge_types"]
    assert "IN_CLINICAL_TRIALS_FOR" not in EDGES["predicate_mapping"]
    for name, spec in EDGES["edge_types"].items():
        assert "min_evidence_strength" not in spec and "max_evidence_strength" not in spec, name
    assert not hasattr(cv, "validate_treats_threshold")


@pytest.mark.parametrize("strength", [1, 2, 3, 4, 5])
def test_a_treats_claim_is_not_flagged_at_any_strength(strength, tmp_path):
    ok, msgs = run(treats(strength), tmp_path)
    assert not [m for m in msgs if "needs evidence_strength" in m or "IN_CLINICAL_TRIALS_FOR" in m], msgs


@pytest.mark.parametrize("status", ["accepted", "pending", "rejected"])
def test_a_treats_claim_at_strength_three_passes_the_predicate_checks_whatever_its_status(status, tmp_path):
    ok, msgs = run(treats(3, status=status), tmp_path)
    assert not [m for m in msgs if "TREATS" in m and "evidence_strength" in m], msgs


# ================================================================================ corpus
def test_the_corpus_has_zero_failures_and_no_strength_warns():
    flagged, failures = [], []
    for f in sorted((REPO / "claims").glob("*/*.json")):
        ok, msgs = cv.validate_file(f, SCHEMA, CONTRACT, RUBRIC, EDGES)
        if not ok:
            failures.append((f.name, errors(msgs)))
        if any("needs evidence_strength" in m for m in warns(msgs)):
            flagged.append(f.stem)
    assert failures == []
    assert flagged == []


def test_the_sprint_claims_have_their_phase2_representation_at_strength_three():
    for cid in SPRINT:
        c = json.loads((REPO / "claims" / "accepted" / f"{cid}.json").read_text())
        assert c["evidence_strength"] == 3
        if cid in CLAIM_ONLY:
            assert c["semantic_triple"] is None and c["graph_representation"] == "claim_only"
        else:
            assert c["semantic_triple"]["predicate"] == "TREATS"


# ==================================================================== predicate lists
def test_predicate_mapping_is_the_only_predicate_list_and_includes_adverse_event():
    assert "allowed_predicates" not in CONTRACT          # removed in v2.5: predicate_mapping is authoritative
    mapping = set(cv.normalize_predicate_mapping(EDGES))
    assert "HAS_ADVERSE_EVENT" in mapping and EDGES["predicate_mapping"]["HAS_ADVERSE_EVENT"] == "biolink:has_adverse_event"
