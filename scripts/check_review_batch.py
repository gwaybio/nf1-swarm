"""Check Rey's temporary handoff against independently supplied IDs, not claim truth."""
import argparse
import json
import re
import sys


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field: {key}")
        obj[key] = value
    return obj


def coverage(expected, rows):
    """Return (held, missing) IDs; raise if the rows themselves cannot be trusted."""
    remaining = set(expected)
    if not remaining or len(remaining) != len(expected) or not all(i.strip() for i in expected):
        raise ValueError("expected IDs must be nonempty and unique")
    if not isinstance(rows, list):
        raise TypeError("expected JSON array")
    held = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "decision", "reason"}:
            raise ValueError("expected exactly id, decision and reason")
        if not all(isinstance(v, str) and v.strip() for v in row.values()):
            raise ValueError("fields must be nonempty strings")
        key = row["id"]
        if key not in remaining:
            raise ValueError(f"unexpected or duplicate ID: {key}")
        if row["decision"] == "hold":
            held.append(key)
        elif row["decision"] not in ("accept", "reject"):
            raise ValueError(f"invalid decision: {key}")
        remaining.remove(key)
    return sorted(held), sorted(remaining)


def check(expected, rows):
    held, missing = coverage(expected, rows)
    if held or missing:
        raise ValueError(f"held: {held}; missing: {missing}")


def check_partition(expected, *groups):
    """Require exact coverage; never infer support from an empty response."""
    if not all(isinstance(group, list) for group in (expected, *groups)):
        raise ValueError("expected lists of IDs")
    actual = [item for group in groups for item in group]
    if not expected or len(set(expected)) != len(expected) or sorted(actual) != sorted(expected):
        raise ValueError(f"review partition mismatch: expected {expected}, received {actual}")


def _check_totals(result):
    """Final claim IDs differ from pending IDs, so compare counts and uniqueness, not commit truth."""
    rows = result["dispositions"]
    seen = set()
    for decision, field in (("accept", "accepted_ids"), ("reject", "rejected_ids")):
        ids = result[field]
        if not isinstance(ids, list) or len(ids) != sum(r["decision"] == decision for r in rows):
            raise ValueError(f"inconsistent {field} count")
        for item in ids:
            if not isinstance(item, str) or not item.strip() or item in seen:
                raise ValueError("invalid or duplicate final ID")
            seen.add(item)
    if seen and not re.fullmatch(r"[0-9a-f]{7,40}", result["commit_sha"]):
        raise ValueError("missing or malformed curation commit")


def review_rey(expected, result):
    """Return (IDs still to settle, problem or None), whatever status Rey reported.

    If the response contradicts itself, no ID in it is trusted as settled.
    """
    try:
        held, missing = coverage(expected, result["dispositions"])
        _check_totals(result)
        unsettled = [i for i in expected if i in held or i in missing]
        if not unsettled and result["status"] != "ok":
            raise ValueError(f"status {result['status']} but every ID is settled")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        return list(expected), f"{type(exc).__name__}: {exc}"
    if missing or (held and result["status"] == "ok"):
        return unsettled, f"status {result['status']}; held: {held}; missing: {missing}"
    return unsettled, None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    args = parser.parse_args()
    try:
        check(args.ids, json.load(sys.stdin, object_pairs_hook=unique_keys))
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{len(args.ids)} dispositions accounted for; not scientific approval")
