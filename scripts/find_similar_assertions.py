"""List pairs of Assertions that may say the same thing, so Stan or a reviewer can compare them. Read-only.

It nominates pairs and never merges. Two Assertions are the same only if their conclusion and scope match, which needs
reading: sharing claims is not enough, and the same conclusion can rest on different claims in different words.

Input: JSON files, each a list of {"id", "statement", "scope", "claims": [claim IDs]}. Give the new Assertions and the
existing ones together; every pair is compared.
Usage: uv run python scripts/find_similar_assertions.py new.json existing.json
"""
import argparse
import json
import math
from collections import Counter
from itertools import combinations
from pathlib import Path

from group_claims import tokens


def wording(a, b):
    """Cosine similarity of the words in the statement and scope, 0 to 1."""
    x, y = (Counter(tokens(f"{r['statement']} {r['scope']}")) for r in (a, b))
    size = math.sqrt(sum(v * v for v in x.values()) * sum(v * v for v in y.values()))
    return sum(x[t] * y[t] for t in x) / size if size else 0.0


def similar(records, min_wording=0.35, min_shared=0.5):
    """Pairs with alike wording, or where one shares at least min_shared of the smaller claim list. Closest first."""
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError(f"repeated Assertion id: {sorted(i for i, n in Counter(ids).items() if n > 1)}")
    pairs = []
    for a, b in combinations(sorted(records, key=lambda r: r["id"]), 2):
        shared = sorted(set(a["claims"]) & set(b["claims"]))
        overlap = len(shared) / max(1, min(len(set(a["claims"])), len(set(b["claims"]))))
        alike = wording(a, b)
        if alike >= min_wording or overlap >= min_shared:
            pairs.append({"ids": [a["id"], b["id"]], "wording": round(alike, 2), "shared_claims": shared,
                          "statements": [a["statement"], b["statement"]], "scopes": [a["scope"], b["scope"]]})
    return sorted(pairs, key=lambda p: (-p["wording"], -len(p["shared_claims"]), p["ids"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--min-wording", type=float, default=0.35)
    parser.add_argument("--min-shared", type=float, default=0.5)
    args = parser.parse_args()
    try:
        found = similar([r for f in args.files for r in json.loads(f.read_text())], args.min_wording, args.min_shared)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(found, indent=1, ensure_ascii=False))
