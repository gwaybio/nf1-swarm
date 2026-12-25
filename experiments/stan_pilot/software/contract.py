"""Validation of trial inputs and harness results against the provisional contract.

Automated checks only: schema, IDs, revision, evidence boundary, duplicate IDs, packet hashes, withdrawals. They say
nothing about whether a candidate is scientifically right.

Outcome classes for one call, kept apart on purpose:
  transport_failure   the harness reported an error (output must then be null)
  schema_failure      the envelope or the model output does not match its schema
  boundary_violation  schema-valid output that cites a claim outside the packet, a withdrawn claim or a duplicate
  abstention          valid output with no candidate and a substantive reason
  valid_candidates    valid output with one or two candidates
Whether retrieval was empty (only the seed supplied) is a separate flag, not an outcome.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

from packet import estimate_tokens, packet_hash

SCHEMA_DIR = Path(__file__).resolve().parent / "schema"
FORBIDDEN_KEYS = ("expected", "criteria", "rubric", "reviewer", "answer_key", "gold", "acceptance")
METRIC_KEYS = ("model", "reasoning_effort", "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens",
               "elapsed_seconds", "cost_usd")


@lru_cache(maxsize=None)
def schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text())


def _schema_errors(name: str, doc) -> list[dict]:
    v = Draft202012Validator(schema(name))
    return [issue("error", f"{name}_schema", f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message[:200]}")
            for e in sorted(v.iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))]


def issue(level: str, code: str, message: str) -> dict:
    return {"level": level, "code": code, "message": message}


def errors(issues: list[dict]) -> list[dict]:
    return [i for i in issues if i["level"] == "error"]


def validate_input(doc: dict, corpus=None) -> list[dict]:
    """Issues for one trial input. With a Corpus, every packet record must equal the record at the revision."""
    out = _schema_errors("trial_input", doc)
    if out:
        return out
    pk, pv = doc["packet"], doc["provenance"]
    ids = [c["claim_id"] for c in pk["claims"]]
    if ids != pk["requested"]:
        out.append(issue("error", "requested_mismatch", "packet.requested must equal the claim ids of packet.claims, in order"))
    for label, seq in (("requested", pk["requested"]), ("claims", ids)):
        dup = sorted({c for c in seq if seq.count(c) > 1})
        if dup:
            out.append(issue("error", "duplicate_id", f"duplicate claim ids in packet.{label}: {dup}"))
    if pk["revision"] != pv["evidence_revision"]:
        out.append(issue("error", "revision_mismatch", "packet.revision differs from provenance.evidence_revision"))
    if pv["supplied_ids"] != pk["requested"]:
        out.append(issue("error", "supplied_mismatch", "provenance.supplied_ids differs from packet.requested"))
    if pv["question"] != doc["question"]:
        out.append(issue("error", "question_mismatch", "provenance.question differs from question"))
    if pk["requested"][0] != pv["seed"]["claim_id"]:
        out.append(issue("error", "seed_not_first", "the seed must be the first requested claim"))
    if len(pk["requested"]) > pv["caps"]["max_records"]:
        out.append(issue("error", "cap_exceeded", f"{len(pk['requested'])} records exceed max_records {pv['caps']['max_records']}"))
    if packet_hash(pk) != pv["packet_sha256"]:
        out.append(issue("error", "packet_hash", "packet_sha256 does not match the packet"))
    ceiling = pv["caps"]["max_input_tokens"]
    est = estimate_tokens(pk)
    if ceiling is not None and est > ceiling:
        out.append(issue("error", "token_ceiling", f"packet estimate {est} exceeds ceiling {ceiling}"))
    if doc["provenance"]["caps"].get("packet_token_estimate") not in (None, est):
        out.append(issue("error", "token_estimate", "recorded packet_token_estimate does not match the packet"))
    top_keys = set(doc) | set(pk) | {k for c in pk["claims"] for k in c}
    bad_keys = sorted(k for k in top_keys if any(f in k.lower() for f in FORBIDDEN_KEYS))
    if bad_keys:
        out.append(issue("error", "forbidden_field", f"fields that look like grading material: {bad_keys}"))
    withdrawn = pv["diagnostic"]["withdrawn"]
    if set(withdrawn) & set(pk["requested"]):
        out.append(issue("error", "withdrawn_in_packet", f"withdrawn ids in the packet: {sorted(set(withdrawn) & set(pk['requested']))}"))
    if pv["diagnostic"]["kind"] == "withdrawal" and not withdrawn:
        out.append(issue("error", "withdrawal_empty", "a withdrawal run must name the withdrawn claim"))
    if withdrawn:
        text = json.dumps(pk, ensure_ascii=False)
        for w in withdrawn:
            if f'"{w}"' in text or w in " ".join(str(c.get("notes") or "") for c in pk["claims"]):
                out.append(issue("warning", "withdrawn_id_mentioned", f"{w} is named inside the packet (id only; check what it reveals)"))
            if corpus is not None and w in corpus.records:
                w_rec = corpus.record(w)
                for field in ("claim_text", "source_quote"):
                    frag = (w_rec.get(field) or "").strip()
                    if len(frag) >= 40 and frag in text:
                        out.append(issue("error", "withdrawn_leak", f"text of withdrawn {w} ({field}) appears in the packet"))
    if len(pk["requested"]) == 1:
        out.append(issue("warning", "retrieval_empty", "only the seed was supplied"))
    if corpus is not None:
        if corpus.revision != pk["revision"]:
            out.append(issue("error", "corpus_revision", f"corpus is {corpus.revision}, packet is {pk['revision']}"))
        else:
            for rec in pk["claims"]:
                if corpus.records.get(rec["claim_id"]) != rec:
                    out.append(issue("error", "record_differs", f"{rec['claim_id']} differs from the accepted record at the revision"))
    return out


def validate_result(result, input_doc: dict) -> dict:
    """{'outcome', 'issues', 'flags'} for one harness result against the input that produced it."""
    issues: list[dict] = []
    flags = {"retrieval_empty": len(input_doc["packet"]["requested"]) == 1, "warnings": []}

    def done(outcome):
        flags["warnings"] = sorted({i["code"] for i in issues if i["level"] == "warning"})
        return {"outcome": outcome, "issues": issues, "flags": flags}

    if not isinstance(result, dict):
        issues.append(issue("error", "result_not_object", "the harness result must be one JSON object"))
        return done("schema_failure")
    if result.get("run_id") != input_doc["run_id"]:
        issues.append(issue("error", "run_id_mismatch", f"result run_id {result.get('run_id')!r} != input {input_doc['run_id']!r}"))
        return done("schema_failure")
    env = _schema_errors("harness_result", result)
    issues.extend(env)
    if result.get("error") is not None:
        if result.get("output") is not None and not env:
            issues.append(issue("error", "output_with_error", "output must be null when error is set"))
        return done("transport_failure")
    if env:
        return done("schema_failure")
    metrics = result["metrics"]
    unknown = [k for k in METRIC_KEYS if metrics.get(k) is None]
    if unknown:
        issues.append(issue("warning", "metrics_unknown", f"unknown metrics: {unknown}"))
    out = result["output"]
    shape = _schema_errors("model_output", out)
    if shape:
        issues.extend(shape)
        return done("schema_failure")
    allowed = set(input_doc["packet"]["requested"])
    withdrawn = set(input_doc["provenance"]["diagnostic"]["withdrawn"])
    seen_statements = set()
    for n, cand in enumerate(out["candidates"], 1):
        cited = [e["claim_id"] for e in cand["evidence"]]
        dup = sorted({c for c in cited if cited.count(c) > 1})
        if dup:
            issues.append(issue("error", "duplicate_evidence_id", f"candidate {n} cites {dup} more than once"))
        outside = sorted(set(cited) - allowed)
        if outside:
            issues.append(issue("error", "outside_packet", f"candidate {n} cites claims not in the packet: {outside}"))
        if set(cited) & withdrawn:
            issues.append(issue("error", "withdrawn_cited", f"candidate {n} cites withdrawn {sorted(set(cited) & withdrawn)}"))
        if len(set(cited)) < 2:
            issues.append(issue("warning", "single_claim_candidate", f"candidate {n} rests on one claim"))
        if cand["statement"].strip().casefold() in seen_statements:
            issues.append(issue("warning", "duplicate_statement", f"candidate {n} repeats an earlier statement"))
        seen_statements.add(cand["statement"].strip().casefold())
    if errors(issues):
        return done("boundary_violation")
    return done("abstention" if not out["candidates"] else "valid_candidates")
