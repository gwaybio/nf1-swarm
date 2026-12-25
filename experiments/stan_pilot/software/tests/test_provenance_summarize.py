"""Attaching provenance to a result and summarising run records."""
import json

import pytest
from fixtures import make_corpus
from packet import build_input
from provenance import attach
from summarize import render, summarize
from test_contract import output
from test_contract import result as _result


def result(out, error=None, run_id="runbbb01", **kw):
    r = _result(out, error=error, **kw)
    r["run_id"] = run_id
    return r


@pytest.fixture()
def built():
    c = make_corpus()
    doc, retrieval = build_input(c, "C1", "Do the responses last?", "source_study", "runbbb01")
    return doc, retrieval


def metrics(**kw):
    base = {"model": "m", "reasoning_effort": "low", "input_tokens": 1000, "output_tokens": 200, "cached_tokens": None,
            "reasoning_tokens": None, "elapsed_seconds": 10.0, "cost_usd": None}
    base.update(kw)
    return base


def test_candidate_ids_and_provenance_are_attached_by_software(built):
    doc, retrieval = built
    rec = attach(doc, result(output(("C1", "C2"))), retrieval, "milo123")
    cand = rec["candidates"][0]
    assert rec["outcome"] == "valid_candidates" and cand["trial_candidate_id"] == "runbbb01-c1" and cand["run_id"] == "runbbb01"
    assert cand["schema_version"] == doc["provenance"]["schema_version"]
    assert cand["retrieved_not_used"] == [c for c in doc["packet"]["requested"] if c not in ("C1", "C2")]
    assert rec["retrieved_ids"] == doc["packet"]["requested"] and rec["provenance"] == doc["provenance"]
    assert rec["retrieval"]["retrieval_seconds"] == retrieval["retrieval_seconds"] and rec["harness"]["revision"] == "milo123"


def test_the_model_cannot_supply_identity_fields(built):
    doc, retrieval = built
    out = output(("C1", "C2"))
    out["candidates"][0]["trial_candidate_id"] = "forged"
    assert attach(doc, result(out), retrieval)["outcome"] == "schema_failure"


def test_failures_keep_no_candidates_and_their_class(built):
    doc, retrieval = built
    assert attach(doc, result(None, error="HTTP 500"), retrieval)["outcome"] == "transport_failure"
    bad = attach(doc, result(output(("C1", "C7"))), retrieval)
    assert bad["outcome"] == "boundary_violation" and bad["candidates"] == []


def test_abstention_record_keeps_the_reason(built):
    doc, retrieval = built
    out = {"candidates": [], "abstention_reason": "The claims do not bear on the same question."}
    rec = attach(doc, result(out), retrieval)
    assert rec["outcome"] == "abstention" and rec["abstention_reason"].startswith("The claims")


def records(specs):
    c = make_corpus()
    out = []
    for i, (route, seed, out_, kind, m) in enumerate(specs):
        doc, retr = build_input(c, seed, "selumetinib pain", route, f"run{i:05d}", kind=kind, withdrawn=["C3"] if kind == "withdrawal" else None)
        res = {"run_id": doc["run_id"], "output": out_, "metrics": m, "error": None if out_ is not None else "boom"}
        out.append(attach(doc, res, retr))
    return out


def test_summary_keeps_unknown_apart_from_zero_and_primary_apart_from_diagnostic():
    ok = output(("C1", "C2"))
    abst = {"candidates": [], "abstention_reason": "nothing here bears on the question"}
    recs = records([
        ("entities", "C1", ok, "primary", metrics()),
        ("entities", "C3", abst, "primary", metrics(elapsed_seconds=30.0, input_tokens=None)),
        ("text", "C1", None, "primary", metrics(elapsed_seconds=None)),
        ("text", "C3", output(("C3", "C1")), "primary", metrics(cost_usd=0.5)),
        ("entities", "C1", ok, "rerun", metrics()),
    ])
    s = summarize(recs)
    e = s["primary"]["by_route"]["entities"]
    assert e["runs"] == 2 and e["outcomes"]["valid_candidates"] == 1 and e["outcomes"]["abstention"] == 1
    assert e["metrics"]["input_tokens"] == {"known": 1, "unknown": 1, "sum": 1000}
    assert e["metrics"]["elapsed_seconds"]["median"] == 10.0 and e["metrics"]["elapsed_seconds"]["p90"] == 30.0
    t = s["primary"]["by_route"]["text"]
    assert t["outcomes"]["transport_failure"] == 1 and t["metrics"]["cost_usd"]["known"] == 1 and t["metrics"]["elapsed_seconds"]["known"] == 1
    assert s["diagnostic"]["rerun"]["runs"] == 1 and s["primary"]["all"]["runs"] == 4
    assert s["paired_by_seed"]["C1"]["entities"]["candidates"] == 1 and s["seeds_missing_an_arm"] == []
    assert "unknown metrics are unknown, not zero" in render(s)
    json.dumps(s)


def test_duplicate_run_ids_and_missing_arms_are_reported():
    ok = output(("C1", "C2"))
    recs = records([("entities", "C1", ok, "primary", metrics()), ("text", "C3", ok, "primary", metrics())])
    recs.append(recs[0])
    s = summarize(recs)
    assert s["duplicate_run_ids"] == [recs[0]["run_id"]] and s["seeds_missing_an_arm"] == ["C1", "C3"]
