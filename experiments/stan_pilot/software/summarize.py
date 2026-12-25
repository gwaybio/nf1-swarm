"""Small deterministic summary of run records: raw denominators, no score, no claim of saturation.

Unknown metrics are unknown, never zero: sums and medians use known values only and report how many were known.
Primary calls and diagnostic calls (reruns, changed questions, withdrawals) are summarised separately.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

TOKEN_METRICS = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
OUTCOMES = ("valid_candidates", "abstention", "boundary_violation", "schema_failure", "transport_failure")


def load_records(directory: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))]


def _quantile(values, q: float):
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(q * len(s)) - 1)]


def _known(records, getter):
    vals = [getter(r) for r in records]
    return [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _group(records: list[dict]) -> dict:
    n = len(records)
    out = {"runs": n, "outcomes": {o: sum(1 for r in records if r["outcome"] == o) for o in OUTCOMES},
           "retrieval_empty": sum(1 for r in records if r["flags"].get("retrieval_empty")),
           "candidates": sum(len(r["candidates"]) for r in records),
           "runs_with_candidate": sum(1 for r in records if r["candidates"])}
    out["candidates_per_run"] = round(out["candidates"] / n, 3) if n else None
    metrics = {}
    for k in TOKEN_METRICS + ("cost_usd", "elapsed_seconds"):
        vals = _known(records, lambda r, k=k: r["harness"]["metrics"].get(k))
        metrics[k] = {"known": len(vals), "unknown": n - len(vals), "sum": round(sum(vals), 6) if vals else None}
    for k in ("elapsed_seconds",):
        vals = _known(records, lambda r, k=k: r["harness"]["metrics"].get(k))
        metrics[k].update(median=_quantile(vals, 0.5), p90=_quantile(vals, 0.9), max=max(vals) if vals else None)
    ret = _known(records, lambda r: (r.get("retrieval") or {}).get("retrieval_seconds"))
    metrics["retrieval_seconds"] = {"known": len(ret), "unknown": n - len(ret), "median": _quantile(ret, 0.5), "p90": _quantile(ret, 0.9)}
    both = [(r["retrieval"]["retrieval_seconds"] + r["harness"]["metrics"]["elapsed_seconds"]) for r in records
            if r.get("retrieval") and isinstance(r["harness"]["metrics"].get("elapsed_seconds"), (int, float))]
    metrics["total_seconds_retrieval_plus_generation"] = {"known": len(both), "median": _quantile(both, 0.5), "p90": _quantile(both, 0.9)}
    known_in = [(len(r["candidates"]), r["harness"]["metrics"]["input_tokens"]) for r in records
                if isinstance(r["harness"]["metrics"].get("input_tokens"), int)]
    tok = sum(t for _, t in known_in)
    metrics["candidates_per_million_input_tokens"] = {"runs_known": len(known_in),
                                                      "value": round(1_000_000 * sum(c for c, _ in known_in) / tok, 3) if tok else None}
    out["metrics"] = metrics
    out["models"] = sorted({str(r["harness"]["metrics"].get("model")) for r in records})
    out["reasoning_efforts"] = sorted({str(r["harness"]["metrics"].get("reasoning_effort")) for r in records})
    out["warnings"] = dict(Counter(w for r in records for w in r["flags"].get("warnings", [])))
    return out


def summarize(records: list[dict]) -> dict:
    primary = [r for r in records if r["provenance"]["diagnostic"]["kind"] == "primary"]
    diag = [r for r in records if r["provenance"]["diagnostic"]["kind"] != "primary"]
    by_route = defaultdict(list)
    for r in primary:
        by_route[r["provenance"]["route"]["name"]].append(r)
    ids = Counter(r["run_id"] for r in records)
    pairs: dict = defaultdict(dict)
    for r in primary:
        pairs[r["provenance"]["seed"]["claim_id"]][r["provenance"]["route"]["name"]] = \
            {"outcome": r["outcome"], "candidates": len(r["candidates"]), "supplied": len(r["retrieved_ids"])}
    arms = sorted(by_route)
    incomplete = sorted(s for s, v in pairs.items() if set(v) != set(arms))
    return {
        "records": len(records),
        "duplicate_run_ids": sorted(i for i, c in ids.items() if c > 1),     # an attempt repeated under one id: retries are not allowed
        "primary": {"all": _group(primary), "by_route": {k: _group(v) for k, v in sorted(by_route.items())}},
        "diagnostic": {k: _group(v) for k, v in sorted({kind: [r for r in diag if r["provenance"]["diagnostic"]["kind"] == kind]
                                                         for kind in {r["provenance"]["diagnostic"]["kind"] for r in diag}}.items())},
        "paired_by_seed": {s: pairs[s] for s in sorted(pairs)},
        "seeds_missing_an_arm": incomplete,
        "not_computed": ["rediscovery across arms and equivalence groups (need reviewed grouping)", "reviewer cost",
                         "scientific yield (needs review)", "uncertainty intervals"],
    }


def render(s: dict) -> str:
    lines = [f"records: {s['records']}  duplicate run ids: {s['duplicate_run_ids'] or 'none'}",
             f"{'arm':14s}{'runs':>5s}{'valid':>6s}{'abst':>5s}{'bound':>6s}{'schema':>7s}{'transp':>7s}{'empty':>6s}{'cand':>5s}  gen s med/p90   retr s med/p90"]
    rows = dict(s["primary"]["by_route"])
    rows["ALL PRIMARY"] = s["primary"]["all"]
    for name, g in rows.items():
        o, m = g["outcomes"], g["metrics"]
        lines.append(f"{name:14s}{g['runs']:5d}{o['valid_candidates']:6d}{o['abstention']:5d}{o['boundary_violation']:6d}"
                     f"{o['schema_failure']:7d}{o['transport_failure']:7d}{g['retrieval_empty']:6d}{g['candidates']:5d}  "
                     f"{m['elapsed_seconds'].get('median')}/{m['elapsed_seconds'].get('p90')}   "
                     f"{m['retrieval_seconds']['median']}/{m['retrieval_seconds']['p90']}")
    for kind, g in s["diagnostic"].items():
        lines.append(f"diagnostic {kind}: runs {g['runs']}, outcomes {g['outcomes']}")
    if s["seeds_missing_an_arm"]:
        lines.append(f"seeds missing an arm: {s['seeds_missing_an_arm']}")
    lines.append("unknown metrics are unknown, not zero; not computed: " + "; ".join(s["not_computed"]))
    return "\n".join(lines)
