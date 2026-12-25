"""Input and result validation: every guard is exercised by a case that must fail it."""
import copy

import pytest
from fixtures import make_corpus
from contract import errors, validate_input, validate_result
from packet import build_input, canonical, packet_hash, sha256


@pytest.fixture()
def corpus():
    return make_corpus()


@pytest.fixture()
def doc(corpus):
    d, _ = build_input(corpus, "C1", "Do the responses last?", "source_study", "runaaa01")
    return d


def codes(issues, level="error"):
    return sorted(i["code"] for i in issues if i["level"] == level)


def rehash(d):
    d["provenance"]["packet_sha256"] = packet_hash(d["packet"])
    return d


def output(ids=("C1", "C2"), role="supports"):
    ev = [{"claim_id": c, "role": role, "contribution": "adds a measurement"} for c in ids]
    return {"candidates": [{"statement": "s", "scope": "children", "justification": "j", "limitations": ["small"], "evidence": ev}],
            "abstention_reason": None}


def result(out, error=None, **metrics):
    m = {"model": "m", "reasoning_effort": "low", "input_tokens": 10, "output_tokens": 5, "cached_tokens": 0,
         "reasoning_tokens": 0, "elapsed_seconds": 1.5, "cost_usd": 0.01}
    m.update(metrics)
    return {"run_id": "runaaa01", "output": out, "metrics": m, "error": error}


# ---- inputs ---------------------------------------------------------------------------------------------------
def test_built_input_is_clean_against_the_corpus(doc, corpus):
    assert validate_input(doc, corpus) == []


@pytest.mark.parametrize("mutate,code", [
    (lambda d: d["packet"]["claims"][1].update(claim_text="changed"), "packet_hash"),
    (lambda d: d["packet"].update(revision="b" * 40), "revision_mismatch"),
    (lambda d: d["packet"]["requested"].reverse(), "requested_mismatch"),
    (lambda d: d["provenance"].update(question="another"), "question_mismatch"),
    (lambda d: d["provenance"]["caps"].update(max_records=2), "cap_exceeded"),
    (lambda d: d["provenance"]["caps"].update(max_input_tokens=5), "token_ceiling"),
    (lambda d: d["packet"]["claims"][0].update(expected_answer="x"), "forbidden_field"),
    (lambda d: d["provenance"]["diagnostic"].update(withdrawn=["C2"]), "withdrawn_in_packet"),
    (lambda d: d["provenance"]["diagnostic"].update(kind="withdrawal"), "withdrawal_empty"),
])
def test_input_guards_fire(doc, corpus, mutate, code):
    mutate(doc)
    if code != "packet_hash":            # every other guard is tested with a consistent hash so only it can fire
        rehash(doc)
    assert code in codes(validate_input(doc, corpus))


def test_duplicate_ids_are_refused(doc):
    doc["packet"]["requested"].append(doc["packet"]["requested"][1])
    doc["packet"]["claims"].append(copy.deepcopy(doc["packet"]["claims"][1]))
    doc["provenance"]["supplied_ids"] = list(doc["packet"]["requested"])
    rehash(doc)
    assert "duplicate_id" in codes(validate_input(doc))


def test_seed_must_come_first(doc):
    doc["packet"]["requested"][0], doc["packet"]["requested"][1] = doc["packet"]["requested"][1], doc["packet"]["requested"][0]
    doc["packet"]["claims"][0], doc["packet"]["claims"][1] = doc["packet"]["claims"][1], doc["packet"]["claims"][0]
    doc["provenance"]["supplied_ids"] = list(doc["packet"]["requested"])
    rehash(doc)
    assert "seed_not_first" in codes(validate_input(doc))


def test_a_record_that_differs_from_the_revision_is_caught_only_with_the_corpus(doc, corpus):
    doc["packet"]["claims"][1]["claim_text"] = "edited"
    rehash(doc)
    assert "record_differs" not in codes(validate_input(doc))
    assert "record_differs" in codes(validate_input(doc, corpus))


def test_missing_provenance_field_is_a_schema_error(doc):
    del doc["provenance"]["packet_sha256"]
    assert codes(validate_input(doc)) == ["trial_input_schema"]


def test_withdrawn_text_in_the_packet_is_a_leak(corpus):
    d, _ = build_input(corpus, "C1", "q", "source_study", "runaaa02", kind="withdrawal", withdrawn=["C3"])
    assert validate_input(d, corpus) == []
    leak = corpus.record("C3")["claim_text"] + " (restated for padding, long enough to count as a quotation)"
    c3 = corpus.record("C3")
    c3 = dict(c3, claim_text=leak)
    corpus2 = make_corpus({**corpus.records, "C3": c3})
    d["packet"]["claims"][1]["notes"] = "the paper also says: " + leak
    rehash(d)
    assert "withdrawn_leak" in codes(validate_input(d, corpus2))


def test_withdrawn_id_named_in_a_note_is_a_warning(corpus):
    d, _ = build_input(corpus, "C1", "q", "source_study", "runaaa03", kind="withdrawal", withdrawn=["C3"])
    d["packet"]["claims"][1]["notes"] = "see also C3"
    rehash(d)
    assert "withdrawn_id_mentioned" in codes(validate_input(d), "warning")


# ---- results --------------------------------------------------------------------------------------------------
def test_valid_candidates(doc):
    r = validate_result(result(output()), doc)
    assert r["outcome"] == "valid_candidates" and r["issues"] == [] and r["flags"]["retrieval_empty"] is False


def test_abstention_needs_a_substantive_reason(doc):
    ok = {"candidates": [], "abstention_reason": "The supplied claims measure unrelated outcomes."}
    assert validate_result(result(ok), doc)["outcome"] == "abstention"
    for bad in ({"candidates": [], "abstention_reason": None}, {"candidates": [], "abstention_reason": "no"}):
        assert validate_result(result(bad), doc)["outcome"] == "schema_failure"


def test_reason_with_candidates_is_refused(doc):
    out = output()
    out["abstention_reason"] = "also abstaining for some reason"
    assert validate_result(result(out), doc)["outcome"] == "schema_failure"


@pytest.mark.parametrize("mutate", [
    lambda o: o["candidates"][0]["evidence"][0].update(role="refutes"),
    lambda o: o["candidates"][0].pop("scope"),
    lambda o: o["candidates"].append(copy.deepcopy(o["candidates"][0])) or o["candidates"].append(copy.deepcopy(o["candidates"][0])),
    lambda o: o["candidates"][0].update(confidence=0.9),
    lambda o: o["candidates"][0].update(limitations="small"),
    lambda o: o["candidates"][0]["evidence"].clear(),
    lambda o: o.update(extra=1),
])
def test_schema_failures(doc, mutate):
    out = output()
    mutate(out)
    assert validate_result(result(out), doc)["outcome"] == "schema_failure"


def test_evidence_outside_the_packet_is_a_boundary_violation(doc):
    r = validate_result(result(output(("C1", "C7"))), doc)
    assert r["outcome"] == "boundary_violation" and codes(r["issues"]) == ["outside_packet"]


def test_duplicate_evidence_id_is_a_boundary_violation(doc):
    assert codes(validate_result(result(output(("C1", "C1"))), doc)["issues"]) == ["duplicate_evidence_id"]


def test_withdrawn_claim_cited_is_a_boundary_violation(corpus):
    d, _ = build_input(corpus, "C1", "q", "source_study", "runaaa01", kind="withdrawal", withdrawn=["C3"])
    r = validate_result(result(output(("C1", "C3"))), d)
    assert r["outcome"] == "boundary_violation" and set(codes(r["issues"])) == {"outside_packet", "withdrawn_cited"}


def test_transport_failure_and_its_contract(doc):
    assert validate_result(result(None, error="timeout"), doc)["outcome"] == "transport_failure"
    both = validate_result(result(output(), error="timeout"), doc)
    assert both["outcome"] == "transport_failure" and codes(both["issues"])             # output must be null with an error


def test_run_id_mismatch_and_non_object(doc):
    r = result(output())
    r["run_id"] = "other"
    assert codes(validate_result(r, doc)["issues"]) == ["run_id_mismatch"]
    assert validate_result([1], doc)["outcome"] == "schema_failure"


def test_unknown_metrics_are_a_warning_not_a_zero(doc):
    r = validate_result(result(output(), input_tokens=None, cost_usd=None, model=None), doc)
    assert r["outcome"] == "valid_candidates" and r["flags"]["warnings"] == ["metrics_unknown"]


def test_metrics_with_a_missing_or_extra_field_fail(doc):
    r = result(output())
    del r["metrics"]["cost_usd"]
    assert validate_result(r, doc)["outcome"] == "schema_failure"
    r = result(output())
    r["metrics"]["latency"] = 1
    assert validate_result(r, doc)["outcome"] == "schema_failure"


def test_single_claim_candidate_is_only_a_warning(doc):
    r = validate_result(result(output(("C1",))), doc)
    assert r["outcome"] == "valid_candidates" and r["flags"]["warnings"] == ["single_claim_candidate"]


def test_sparse_retrieval_flag_reaches_the_result(corpus):
    d, _ = build_input(corpus, "C7", "retina", "paths", "runaaa01")
    r = validate_result(result(output(("C7",))), d)
    assert r["flags"]["retrieval_empty"] is True


def test_canonical_hash_helpers_agree():
    assert sha256(canonical({"b": 1, "a": [1]})) == sha256('{"a":[1],"b":1}')
