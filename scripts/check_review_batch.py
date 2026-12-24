"""Check Rey's temporary handoff against independently supplied IDs, not claim truth."""
import argparse
import json
import sys


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field: {key}")
        obj[key] = value
    return obj


def check(expected, rows):
    remaining = set(expected)
    if not remaining or len(remaining) != len(expected) or not all(i.strip() for i in expected):
        raise ValueError("expected IDs must be nonempty and unique")
    if not isinstance(rows, list):
        raise TypeError("expected JSON array")
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "decision", "reason"}:
            raise ValueError("expected exactly id, decision and reason")
        if not all(isinstance(v, str) and v.strip() for v in row.values()):
            raise ValueError("fields must be nonempty strings")
        key = row["id"]
        if key not in remaining:
            raise ValueError(f"unexpected or duplicate ID: {key}")
        if row["decision"] not in ("accept", "reject"):
            raise ValueError(f"unresolved decision: {key}")
        remaining.remove(key)
    if remaining:
        raise ValueError(f"missing decisions: {sorted(remaining)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    args = parser.parse_args()
    try:
        check(args.ids, json.load(sys.stdin, object_pairs_hook=unique_keys))
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{len(args.ids)} dispositions accounted for; not scientific approval")
