"""Turn a route's ranking into one trial input file: the packet the model may see, and provenance it may not.

Rules fixed here (README lists them): the seed is always included; at most `max_records` claims including the seed; a claim
that would push the packet over the token ceiling is omitted whole and logged (never cut down to fit); the packet lists the
seed first and the rest by ascending claim number so position carries no arm signal; no unlogged fallback.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import subprocess
import time
from pathlib import Path

from corpus import Corpus, claim_number
from routes import ROUTES, ROUTE_VERSION

SCHEMA_VERSION = "0.1.0-trial"
TOKEN_METHOD = "ceil(utf8_bytes_of_compact_json/4); heuristic, not a tokenizer"
HERE = Path(__file__).resolve().parent


class PacketError(ValueError):
    pass


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def packet_hash(packet: dict) -> str:
    return sha256(canonical(packet))


def estimate_tokens(obj) -> int:
    return math.ceil(len(canonical(obj).encode("utf-8")) / 4)


def software_state(repo: Path | None = None) -> dict:
    """Revision of the software that produced a file and whether its directory had uncommitted changes."""
    repo = repo or HERE
    try:
        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain", "--", str(HERE)], cwd=repo, text=True).strip())
        return {"revision": rev, "dirty": dirty}
    except (subprocess.CalledProcessError, OSError):
        return {"revision": None, "dirty": None}


def assemble(corpus: Corpus, seed: str, ranked: list[tuple[str, dict]], max_records: int = 12, max_input_tokens: int | None = None):
    """(ordered supplied ids, basis by id, omitted list, omitted_cap_count). The ranked list must not contain the seed."""
    if seed not in corpus.records:
        raise PacketError(f"seed {seed} is not an accepted claim at {corpus.revision}")
    def size(ids):                       # the whole packet, envelope included, is what the model is given
        return estimate_tokens({"revision": corpus.revision, "requested": ids, "claims": [corpus.record(c) for c in ids]})

    if max_input_tokens is not None and size([seed]) > max_input_tokens:
        raise PacketError(f"seed {seed} alone exceeds the token ceiling ({size([seed])} > {max_input_tokens})")
    chosen, basis, omitted = [seed], {seed: {"basis": "seed"}}, []
    cap_count = 0
    for cid, why in ranked:
        if len(chosen) >= max_records:
            cap_count += 1
            continue
        if max_input_tokens is not None and size(chosen + [cid]) > max_input_tokens:
            omitted.append({"claim_id": cid, "reason": "token_ceiling"})
            continue
        chosen.append(cid)
        basis[cid] = why
    ordered = [seed] + sorted(chosen[1:], key=claim_number)
    return ordered, basis, omitted, cap_count


def build_input(corpus: Corpus, seed: str, question: str, route: str, run_id: str, *, trigger: str = "systematic",
                stratum: str | None = None, sampling_seed=None, max_records: int = 12, max_input_tokens: int | None = None,
                overrides: dict | None = None, kind: str = "primary", withdrawn: list[str] | None = None,
                base_run_id: str | None = None, order_seed: int | None = None, position: int | None = None,
                software: dict | None = None):
    """(trial input document, retrieval record). Retrieval timing is returned apart from the input on purpose."""
    withdrawn = sorted(set(withdrawn or []), key=claim_number)
    if seed in withdrawn:
        raise PacketError("the seed cannot be withdrawn")
    if route not in ROUTES:
        raise PacketError(f"unknown route {route!r}; choose one of {sorted(ROUTES)}")
    t0 = time.perf_counter()
    result = ROUTES[route](corpus, seed, set(withdrawn), question, overrides)
    t1 = time.perf_counter()
    ordered, basis, omitted, cap_count = assemble(corpus, seed, result.ranked, max_records, max_input_tokens)
    t2 = time.perf_counter()
    packet = {"revision": corpus.revision, "requested": ordered, "claims": [copy.deepcopy(corpus.record(c)) for c in ordered]}
    ranked_ids = result.ids()
    if withdrawn:
        omitted = omitted + [{"claim_id": c, "reason": "withdrawn"} for c in withdrawn]
    provenance = {
        "schema_version": SCHEMA_VERSION,
        "trigger": trigger,
        "question": question,
        "seed": {"claim_id": seed, "stratum": stratum, "sampling_seed": sampling_seed},
        "route": {"name": result.name, "version": result.version or ROUTE_VERSION, "parameters": result.parameters,
                  "basis": result.notes},
        "evidence_revision": corpus.revision,
        "eligible": {"count": len(ranked_ids), "ranked_sha256": sha256(canonical(ranked_ids)), "ranked_head": ranked_ids[:100]},
        "supplied_ids": ordered,
        "supplied_basis": basis,
        "omitted": omitted,
        "omitted_cap_count": cap_count,
        "packet_sha256": packet_hash(packet),
        "caps": {"max_records": max_records, "max_input_tokens": max_input_tokens, "token_estimate_method": TOKEN_METHOD,
                 "packet_token_estimate": estimate_tokens(packet)},
        "software": software if software is not None else software_state(),
        "diagnostic": {"kind": kind, "withdrawn": withdrawn, "base_run_id": base_run_id},
        "arm_order": {"order_seed": order_seed, "position": position},
    }
    doc = {"run_id": run_id, "question": question, "packet": packet, "provenance": provenance}
    retrieval = {"run_id": run_id, "route": result.name,
                 "route_seconds": round(t1 - t0, 6), "assemble_seconds": round(t2 - t1, 6),
                 "retrieval_seconds": round(t2 - t0, 6), "eligible_count": len(ranked_ids), "supplied_count": len(ordered),
                 "timing_scope": "route ranking plus packet assembly; corpus load excluded"}
    return doc, retrieval
