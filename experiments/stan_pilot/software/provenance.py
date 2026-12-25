"""Attach software-owned provenance to a harness result and keep the discovery event apart from its candidates.

The model never supplies a candidate id, schema version, run id or provenance. After a call, software writes one run
record: the event (provenance, retrieval timing, harness metrics, outcome) plus the candidates it yielded, each pointing
back to the event by run_id. Retrieved-but-unused claims are kept separate from the claims a candidate cites. Review,
equivalence groups and supersession belong in other files and are not written here.
"""
from __future__ import annotations

from jsonschema import Draft202012Validator

from contract import errors, schema, validate_result
from packet import SCHEMA_VERSION


def trial_candidate_id(run_id: str, index: int) -> str:
    return f"{run_id}-c{index}"


def attach(input_doc: dict, result, retrieval: dict | None, harness_revision: str | None = None) -> dict:
    check = validate_result(result, input_doc)
    ok = check["outcome"] == "valid_candidates"
    candidates = []
    if ok:
        retrieved = input_doc["packet"]["requested"]
        for i, cand in enumerate(result["output"]["candidates"], 1):
            cited = {e["claim_id"] for e in cand["evidence"]}
            candidates.append({
                "trial_candidate_id": trial_candidate_id(input_doc["run_id"], i),
                "schema_version": SCHEMA_VERSION,
                "run_id": input_doc["run_id"],
                **cand,
                "retrieved_not_used": [c for c in retrieved if c not in cited],
            })
    out = result.get("output") if isinstance(result, dict) else None
    record = {
        "schema_version": SCHEMA_VERSION,
        "run_id": input_doc["run_id"],
        "outcome": check["outcome"],
        "flags": check["flags"],
        "issues": check["issues"],
        "provenance": input_doc["provenance"],
        "retrieval": retrieval,
        "harness": {"revision": harness_revision,
                    "metrics": result.get("metrics") if isinstance(result, dict) and isinstance(result.get("metrics"), dict) else {}},
        "retrieved_ids": input_doc["packet"]["requested"],
        "abstention_reason": out["abstention_reason"] if isinstance(out, dict) and check["outcome"] in ("valid_candidates", "abstention") else None,
        "error": result.get("error") if isinstance(result, dict) else "result is not an object",
        "candidates": candidates,
    }
    problems = [e.message for e in Draft202012Validator(schema("run_record")).iter_errors(record)]
    if problems:
        raise ValueError(f"run record does not match its schema: {problems[:3]}")
    return record


def has_errors(record: dict) -> bool:
    return bool(errors(record["issues"]))
