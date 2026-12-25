"""Command line for the pilot software. Artifacts go to a directory you name, which must be outside the repository.

  cli.py build-input   --revision REV --seed C123 --question "..." --routes source_study,entities,paths,text --out DIR
  cli.py validate-input FILE... [--revision REV]        (with --revision: records are compared with the corpus)
  cli.py validate-result --input FILE --result FILE
  cli.py attach        --input FILE --result FILE [--retrieval FILE] [--harness-revision SHA] --out DIR
  cli.py summarize     RECORD_DIR [--json]

No model call, no network, no database. Exit status: 0 clean, 1 an error-level issue, 2 usage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from contract import errors, validate_input, validate_result            # noqa: E402
from corpus import REPO_ROOT, Corpus, load_accepted                       # noqa: E402
from packet import PacketError, build_input, software_state               # noqa: E402
from provenance import attach, has_errors                                 # noqa: E402
from routes import ROUTES                                                 # noqa: E402
from summarize import load_records, render, summarize                     # noqa: E402


def outside_repo(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if p == REPO_ROOT or REPO_ROOT in p.parents:
        sys.exit(f"refusing to write experiment artifacts inside the repository: {p}")
    return p


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=False) + "\n")


def make_run_id(revision, seed, route, question, kind, withdrawn, rerun) -> str:
    key = json.dumps([revision, seed, route, question, kind, sorted(withdrawn), rerun])
    return "r" + hashlib.sha256(key.encode()).hexdigest()[:10]


def cmd_build(a) -> int:
    out = outside_repo(a.out)
    question = Path(a.question_file).read_text().strip() if a.question_file else a.question
    if not question:
        sys.exit("a question is required")
    routes = [r.strip() for r in a.routes.split(",") if r.strip()]
    unknown = [r for r in routes if r not in ROUTES]
    if unknown:
        sys.exit(f"unknown routes {unknown}; choose from {sorted(ROUTES)}")
    t0 = time.perf_counter()
    commit, records = load_accepted(a.revision, Path(a.repo) if a.repo else REPO_ROOT)
    corpus = Corpus(commit, records)
    load_s = round(time.perf_counter() - t0, 3)
    if a.order_seed is not None:
        random.Random(a.order_seed).shuffle(routes)
    sw = software_state()
    withdrawn = [w for w in a.withdraw.split(",") if w] if a.withdraw else []
    kind = a.kind or ("withdrawal" if withdrawn else "primary")
    manifest = []
    for pos, route in enumerate(routes, 1):
        run_id = a.run_id if (a.run_id and len(routes) == 1) else make_run_id(commit, a.seed, route, question, kind, withdrawn, a.rerun_index)
        try:
            doc, retrieval = build_input(corpus, a.seed, question, route, run_id, trigger=a.trigger, stratum=a.stratum,
                                         sampling_seed=a.sampling_seed, max_records=a.max_records, max_input_tokens=a.max_input_tokens,
                                         kind=kind, withdrawn=withdrawn, base_run_id=a.base_run_id,
                                         order_seed=a.order_seed, position=pos if a.order_seed is not None else None, software=sw)
        except PacketError as e:
            sys.exit(f"cannot build {route}: {e}")
        retrieval["corpus_load_seconds"] = load_s
        problems = errors(validate_input(doc, corpus))
        if problems:
            sys.exit(f"built input failed its own validation: {problems}")
        write_json(out / "inputs" / f"{run_id}.json", doc)
        write_json(out / "retrieval" / f"{run_id}.json", retrieval)
        manifest.append({"run_id": run_id, "seed": a.seed, "route": route, "kind": kind, "supplied": len(doc["packet"]["requested"]),
                         "eligible": doc["provenance"]["eligible"]["count"], "retrieval_seconds": retrieval["retrieval_seconds"]})
    with (out / "manifest.jsonl").open("a") as fh:
        for m in manifest:
            fh.write(json.dumps(m) + "\n")
    for m in manifest:
        print(json.dumps(m))
    return 0


def cmd_validate_input(a) -> int:
    corpus = None
    if a.revision:
        commit, records = load_accepted(a.revision, Path(a.repo) if a.repo else REPO_ROOT)
        corpus = Corpus(commit, records)
    bad = 0
    for f in a.files:
        issues = validate_input(json.loads(Path(f).read_text()), corpus)
        bad += bool(errors(issues))
        print(json.dumps({"file": f, "errors": len(errors(issues)), "issues": issues}))
    return 1 if bad else 0


def cmd_validate_result(a) -> int:
    res = validate_result(json.loads(Path(a.result).read_text()), json.loads(Path(a.input).read_text()))
    print(json.dumps(res, indent=1))
    return 1 if errors(res["issues"]) else 0


def cmd_attach(a) -> int:
    out = outside_repo(a.out)
    doc = json.loads(Path(a.input).read_text())
    result = json.loads(Path(a.result).read_text())
    retrieval = json.loads(Path(a.retrieval).read_text()) if a.retrieval else None
    record = attach(doc, result, retrieval, a.harness_revision)
    write_json(out / f"{doc['run_id']}.json", record)
    print(json.dumps({"run_id": doc["run_id"], "outcome": record["outcome"], "candidates": len(record["candidates"])}))
    return 1 if has_errors(record) else 0


def cmd_summarize(a) -> int:
    s = summarize(load_records(Path(a.dir)))
    print(json.dumps(s, indent=1) if a.json else render(s))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-input")
    b.add_argument("--revision", required=True)
    b.add_argument("--repo", help="git repository holding claims/accepted (default: this repository)")
    b.add_argument("--seed", required=True)
    b.add_argument("--question")
    b.add_argument("--question-file")
    b.add_argument("--routes", default=",".join(ROUTES))
    b.add_argument("--out", required=True)
    b.add_argument("--run-id")
    b.add_argument("--trigger", choices=["systematic", "question_driven"], default="systematic")
    b.add_argument("--stratum")
    b.add_argument("--sampling-seed")
    b.add_argument("--max-records", type=int, default=12)
    b.add_argument("--max-input-tokens", type=int, default=None)
    b.add_argument("--kind", choices=["primary", "rerun", "changed_question", "withdrawal"])
    b.add_argument("--withdraw", help="comma-separated claim ids removed from eligibility (withdrawal diagnostic)")
    b.add_argument("--base-run-id")
    b.add_argument("--rerun-index", type=int, default=0)
    b.add_argument("--order-seed", type=int)
    b.set_defaults(fn=cmd_build)
    v = sub.add_parser("validate-input")
    v.add_argument("files", nargs="+")
    v.add_argument("--revision")
    v.add_argument("--repo")
    v.set_defaults(fn=cmd_validate_input)
    r = sub.add_parser("validate-result")
    r.add_argument("--input", required=True)
    r.add_argument("--result", required=True)
    r.set_defaults(fn=cmd_validate_result)
    t = sub.add_parser("attach")
    t.add_argument("--input", required=True)
    t.add_argument("--result", required=True)
    t.add_argument("--retrieval")
    t.add_argument("--harness-revision")
    t.add_argument("--out", required=True)
    t.set_defaults(fn=cmd_attach)
    s = sub.add_parser("summarize")
    s.add_argument("dir")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_summarize)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
