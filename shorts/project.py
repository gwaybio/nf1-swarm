"""Export a small, auditable subset from a validated NF1-swarm plan. No database writes."""

import collections
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def export(plan, revision, directory=HERE):
    cfg = json.loads((directory / "episode.json").read_text())
    positive = [e for e in plan["edges"] if e["polarity"] == "positive"]
    claims = {c["claim_id"]: c for c in plan["claims"]}
    degree = collections.defaultdict(set)
    for e in positive:
        a, b = e["subject"], e["object"]
        degree[a].add(b)
        degree[b].add(a)
    ids = set()
    rows = {}
    keys = set()
    for key, (left, right, pred, verb, cid) in cfg["links"].items():
        a, b = cfg["nodes"][left][0], cfg["nodes"][right][0]
        hits = [
            e
            for e in positive
            if (e["subject"], e["object"], e["predicate"]) == (a, b, pred)
            and cid in e["claim_ids"]
        ]
        if len(hits) != 1:
            raise ValueError(f"Unverified graph edge: {key} {cid}")
        rows[key] = [a, pred, b, cid]
        ids.add(cid)
        keys.update([a, b])
    for cut in cfg["cuts"].values():
        for shot in cut["scenes"]:
            assert shot["link"] in rows
            ids.update(shot.get("extra", []))
    repo_root = HERE.parent
    evidence = {}
    for cid in sorted(ids):
        c = claims[cid]
        pm = c["pmid"]
        pub = plan["publications"][pm]
        raw_links = c["links"]
        try:
            raw_claim = json.loads(
                subprocess.check_output(
                    ["git", "--no-replace-objects", "-C", str(repo_root), "show", f"{revision}:claims/accepted/{cid}.json"],
                    text=True,
                )
            )
            raw_links = [[r["edge_type"], r["identifier"]] for r in raw_claim.get("related_nodes", [])]
        except (subprocess.SubprocessError, KeyError, json.JSONDecodeError):
            pass
        evidence[cid] = dict(
            pmid=pm,
            title=pub["title"],
            year=pub["year"],
            claim=c["props"]["claim_text"],
            links=raw_links,
        )
    # Perimeter stars are actual neighbors, not random pairings.
    links = [
        [e["subject"], e["object"], e["predicate"], len(e["claim_ids"])]
        for e in positive
        if e["subject"] in keys or e["object"] in keys
    ]
    out = dict(
        revision=revision,
        featured=rows,
        evidence=evidence,
        links=links,
        degree={
            s: len(degree[s]) for s in sorted(set(v for row in links for v in row[:2]))
        },
    )
    (directory / "graph.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(
        revision,
        len(rows),
        "featured links,",
        len(evidence),
        "claims,",
        len(links),
        "local edges",
    )


if __name__ == "__main__":
    repo = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(repo))
    from scripts.build_graph import load_inputs, make_plan

    export(
        make_plan(load_inputs(repo)),
        subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
        ).strip(),
    )
