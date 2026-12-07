"""Shared machinery for the claim-structure backfill scripts (issue 186, step 4).

Each backfill script defines a transform(claim, ctx) -> (new_claim, notes) for one field group and calls
run_backfill(). run_backfill:
  * reads every claims/*/*.json, applies the transform, and refuses to write a claim whose change touches a
    key outside the script's declared `touches` set (a script cannot change anything else by accident);
  * prints, per field, how many claims carry the field before and after;
  * with --apply writes the changed claims (the same indent=2 JSON the files already use);
  * writes scripts/backfill/reports/<name>.json (not kept in git): the changed files and the notes (items nothing here may
    decide: they are for Dirk or Rey).
A transform never invents a value: when the data does not give one it leaves the field alone and adds a note.
"""
import argparse
import copy
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLAIMS = REPO / "claims"
REPORTS = Path(__file__).resolve().parent / "reports"


def label(path):
    return Path(path).stem


def load_claims(claims_dir=CLAIMS):
    out = {}
    for p in sorted(Path(claims_dir).glob("*/*.json")):
        out[p] = json.loads(p.read_text(encoding="utf-8"))
    return out


def dump(claim):
    return json.dumps(claim, indent=2, ensure_ascii=False) + "\n"


def changed_keys(old, new):
    return sorted(k for k in set(old) | set(new) if old.get(k, "<absent>") != new.get(k, "<absent>")
                  or (k in old) != (k in new))


def present(claims, field):
    return sum(1 for c in claims.values() if c.get(field) is not None)


def run_backfill(name, transform, touches, fields, argv=None, claims_dir=CLAIMS, reports_dir=REPORTS, ctx=None,
                 extra_args=None, counts=None):
    ap = argparse.ArgumentParser(description=(getattr(sys.modules.get(transform.__module__), "__doc__", None) or name).split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the changed claim files (default: dry run)")
    ap.add_argument("--claims-dir", type=Path, default=claims_dir)
    if extra_args:
        extra_args(ap)
    args = ap.parse_args(argv)
    ctx = dict(ctx or {})
    ctx["args"] = args
    before = load_claims(args.claims_dir)
    after, notes, changed = {}, [], {}
    for path, claim in before.items():
        new, n = transform(copy.deepcopy(claim), {**ctx, "path": path})
        keys = changed_keys(claim, new)
        stray = set(keys) - set(touches)
        if stray:
            raise SystemExit(f"{label(path)}: {name} would change {sorted(stray)}, outside its declared {sorted(touches)}")
        after[path] = new
        notes += [{"claim": label(path), **item} for item in n]
        if keys:
            changed[path] = keys
    print(f"{name}: {len(before)} claims, {len(changed)} changed" + ("" if args.apply else " (dry run: nothing written)"))
    print(f"  {'field':28s} {'before':>7s} {'after':>7s}   (claims carrying a non-null value)")
    for f in fields:
        print(f"  {f:28s} {present(before, f):7d} {present(after, f):7d}")
    counts = counts or {}
    for text, test in counts.items():
        print(f"  {text:28s} {sum(1 for c in before.values() if test(c)):7d} {sum(1 for c in after.values() if test(c)):7d}")
    print(f"  claims with a note for Dirk or Rey: {len({n['claim'] for n in notes})} ({len(notes)} notes)")
    for (field, msg), n in Counter((n["field"], n["message"]) for n in notes).most_common(12):
        print(f"    note x{n} [{field}] {msg}")
    if args.apply:
        for path, claim in after.items():
            if path in changed:
                path.write_text(dump(claim), encoding="utf-8")
        reports_dir.mkdir(parents=True, exist_ok=True)
        report = {"script": name,
                  "changed": [{"file": str(p.relative_to(args.claims_dir.parent)) if args.claims_dir.parent in p.parents else str(p),
                               "keys": k} for p, k in changed.items()],
                  "notes": notes,
                  "counts": {**{f: {"before": present(before, f), "after": present(after, f)} for f in fields},
                             **{t: {"before": sum(1 for c in before.values() if fn(c)), "after": sum(1 for c in after.values() if fn(c))}
                                for t, fn in counts.items()}}}
        (reports_dir / f"{name}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  wrote {len(changed)} files and scripts/backfill/reports/{name}.json")
    return after, notes, changed


def value_counts(claims, field):
    return Counter(str(c.get(field)) for c in claims.values())
