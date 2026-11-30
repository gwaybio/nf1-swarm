"""Phase 1 of the outcome-representation rollout: graph_representation and the TREATS threshold.

Run:  uv run --extra dev pytest scientific-governance -q
Covers claims/schema.json (graph_representation) and claim_validator.py
(validate_graph_representation, validate_treats_threshold). Offline.
"""
import copy
import json
from pathlib import Path

import pytest

import claim_validator as cv  # pytest puts this directory on sys.path

REPO = Path(__file__).parent.parent.parent
SCHEMA, CONTRACT, RUBRIC, EDGES = cv.load_specs()
PENDING = json.loads((REPO / "claims/pending/pending_035270cb.json").read_text())
ACCEPTED = json.loads((REPO / "claims/accepted/C0001.json").read_text())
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


def test_only_the_seven_phase2_claims_have_a_null_triple():
    accepted = sorted((REPO / "claims" / "accepted").glob("*.json"))
    assert accepted
    nulls = [f.stem for f in accepted if json.loads(f.read_text()).get("semantic_triple") is None]
    assert nulls == CLAIM_ONLY


# ============================================================== treats_strength_threshold
def treats(strength, status="accepted", predicate="TREATS"):
    c = copy.deepcopy(ACCEPTED)
    c["status"] = status
    c["evidence_strength"] = strength
    c["semantic_triple"] = {**c["semantic_triple"], "predicate": predicate}
    return c


def with_enforcement(value):
    contract = copy.deepcopy(CONTRACT)
    contract["treats_strength_threshold"]["enforcement"] = value
    return contract


def test_the_contract_threshold_is_the_one_the_tests_assume():
    rule = CONTRACT["treats_strength_threshold"]
    assert (rule["predicate"], rule["min_evidence_strength"], rule["enforcement"]) == ("TREATS", 4, "WARN")


@pytest.mark.parametrize("strength, flagged", [(1, True), (2, True), (3, True), (4, False), (5, False)])
def test_the_threshold_boundary_is_below_four(strength, flagged):
    msgs = only(treats(strength), cv.validate_treats_threshold)
    assert bool(msgs) is flagged, msgs
    if flagged:
        assert msgs[0].startswith("WARN: TREATS needs evidence_strength >= 4") and "IN_CLINICAL_TRIALS_FOR" in msgs[0]


def test_the_default_enforcement_is_warn_and_the_claim_still_passes(tmp_path):
    ok, msgs = run(treats(3), tmp_path)
    assert ok and any("TREATS needs evidence_strength" in m for m in warns(msgs)), msgs


def test_enforcement_fail_rejects_the_claim_without_the_warn_prefix(tmp_path):
    contract = with_enforcement("FAIL")
    msgs = only(treats(3), cv.validate_treats_threshold, contract)
    assert len(msgs) == 1 and msgs[0].startswith("Contract: TREATS needs") and not msgs[0].startswith("WARN")
    ok, full = run(treats(3), tmp_path, contract)
    assert not ok and any("TREATS needs" in m for m in errors(full))
    assert run(treats(4), tmp_path, contract)[0]


def test_other_predicates_are_not_checked_whatever_the_strength():
    for predicate in ("IN_CLINICAL_TRIALS_FOR", "INHIBITS", "TARGETS"):
        assert only(treats(1, predicate=predicate), cv.validate_treats_threshold) == []


def test_the_predicate_and_the_minimum_come_from_the_contract():
    contract = copy.deepcopy(CONTRACT)
    contract["treats_strength_threshold"].update({"predicate": "INHIBITS", "min_evidence_strength": 2})
    assert only(treats(1, predicate="INHIBITS"), cv.validate_treats_threshold, contract)
    assert only(treats(2, predicate="INHIBITS"), cv.validate_treats_threshold, contract) == []
    assert only(treats(1), cv.validate_treats_threshold, contract) == []


@pytest.mark.parametrize("status, flagged", [("accepted", True), ("pending", True), ("rejected", False)])
def test_rejected_claims_are_exempt(status, flagged):
    assert bool(only(treats(3, status=status), cv.validate_treats_threshold)) is flagged


def test_a_null_triple_is_not_checked():
    assert only({**treats(3), "semantic_triple": None}, cv.validate_treats_threshold) == []


@pytest.mark.parametrize("bad", [None, {}, {"predicate": "TREATS", "min_evidence_strength": 4},
                                 {"predicate": "TREATS", "min_evidence_strength": 4, "enforcement": "ERROR"},
                                 {"predicate": "TREATS", "min_evidence_strength": "4", "enforcement": "WARN"},
                                 {"predicate": "TREATS", "min_evidence_strength": True, "enforcement": "WARN"}])
def test_a_contract_without_a_usable_threshold_block_is_a_spec_error(bad):
    contract = {k: v for k, v in CONTRACT.items() if k != "treats_strength_threshold"}
    if bad is not None:
        contract["treats_strength_threshold"] = bad
    with pytest.raises(cv.SpecError):
        cv.validate_treats_threshold(treats(3), contract)
    # a claim without a triple never needs it
    assert cv.validate_treats_threshold({**ACCEPTED, "semantic_triple": None}, contract) == []


# ================================================================================ corpus
def test_the_corpus_has_zero_failures_and_no_treats_warns():
    flagged, failures = [], []
    for f in sorted((REPO / "claims").glob("*/*.json")):
        ok, msgs = cv.validate_file(f, SCHEMA, CONTRACT, RUBRIC, EDGES)
        if not ok:
            failures.append((f.name, errors(msgs)))
        if any("TREATS needs" in m for m in warns(msgs)):
            flagged.append(f.stem)
    assert failures == []
    assert flagged == []        # phase 2: the nine SPRINT WARNs are gone


def test_the_sprint_claims_have_their_phase2_representation_at_strength_three():
    for cid in SPRINT:
        c = json.loads((REPO / "claims" / "accepted" / f"{cid}.json").read_text())
        assert c["evidence_strength"] == 3
        if cid in CLAIM_ONLY:
            assert c["semantic_triple"] is None and c["graph_representation"] == "claim_only"
        else:
            assert c["semantic_triple"]["predicate"] == "IN_CLINICAL_TRIALS_FOR"


# ==================================================================== predicate lists
def test_the_contract_allowed_predicates_match_the_edge_constraints_mapping_including_adverse_event():
    mapping = set(cv.normalize_predicate_mapping(EDGES))
    assert set(CONTRACT["allowed_predicates"]) == mapping
    assert "HAS_ADVERSE_EVENT" in mapping and EDGES["predicate_mapping"]["HAS_ADVERSE_EVENT"] == "biolink:has_adverse_event"


# ============================================== a SpecError during a claim is exit 2, not a traceback
def _patch_contract(monkeypatch, tmp_path, drop):
    contract = {k: v for k, v in CONTRACT.items() if k != drop}
    cv_path = tmp_path / "claim_contract.yaml"
    cv_path.write_text(cv.yaml.safe_dump(contract))
    monkeypatch.setattr(cv, "CONTRACT_PATH", cv_path)


def test_main_returns_2_when_a_claim_needs_a_contract_block_that_is_missing(monkeypatch, tmp_path, capsys):
    _patch_contract(monkeypatch, tmp_path, "treats_strength_threshold")        # the corpus has TREATS claims
    assert cv.main() == 2
    err = capsys.readouterr().err
    assert "treats_strength_threshold" in err and err.startswith("ERROR:")


@pytest.mark.parametrize("drop", ["secondary_evidence_type_override", "source_tier"])
def test_main_returns_2_for_a_secondary_claim_when_its_block_is_missing(monkeypatch, tmp_path, capsys, drop):
    pending = tmp_path / "pending"
    pending.mkdir()
    sec = {**PENDING, "source_tier": "secondary", "cited_pmids": ["32187457"], "evidence_strength": 2,
           "evidence_type": "expert_opinion", "claim_type": "phenotype_association"}
    (pending / "pending_aaaaaaaa.json").write_text(json.dumps(sec))
    for name in ("ACCEPTED_DIR", "REJECTED_DIR"):
        monkeypatch.setattr(cv, name, tmp_path / "none")
    monkeypatch.setattr(cv, "PENDING_DIR", pending)
    _patch_contract(monkeypatch, tmp_path, drop)
    assert cv.main() == 2
    assert "ERROR:" in capsys.readouterr().err
