#!/usr/bin/env python3
"""Sync claim_text from claims/accepted/*.json onto the live Claim nodes. Dry run by default.

    uv run python scripts/sync_claim_text.py            # report what would change, writes nothing
    uv run python scripts/sync_claim_text.py --apply    # write it

Scope, on purpose narrow: accepted claims only (file status accepted AND node status accepted), and only the
claim_text property. It never touches edges, triples, notes or any other property, and never creates a node:
a claim file with no Claim node in the graph is reported and skipped. --apply runs in one transaction and
re-reads afterwards. NEO4J_PASSWORD must be in the environment (no default); NEO4J_URI overrides the bolt URI.
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_files(claims_dir):
    out = {}
    for f in sorted(glob.glob(str(Path(claims_dir) / "*.json"))):
        j = json.loads(Path(f).read_text())
        if j.get("status") == "accepted":
            out[j["claim_id"]] = j["claim_text"]
    return out


def plan(files, live):
    """files: {id: text} from accepted claim files. live: {id: {'status','text'}} from the graph.
    Returns (changes [(id, old, new)], missing [id], not_accepted [id])."""
    changes, missing, not_accepted = [], [], []
    for cid, text in files.items():
        node = live.get(cid)
        if node is None:
            missing.append(cid)
        elif node["status"] != "accepted":
            not_accepted.append(cid)
        elif node["text"] != text:
            changes.append((cid, node["text"], text))
    return changes, missing, not_accepted


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    ap.add_argument("--claims-dir", default=str(ROOT / "claims" / "accepted"))
    a = ap.parse_args(argv)
    pw = os.environ.get("NEO4J_PASSWORD")
    if not pw:
        sys.exit("NEO4J_PASSWORD is not set in the environment. Not using a default. Stopping.")
    from neo4j import GraphDatabase
    driver = GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://localhost:7687"), auth=("neo4j", pw))
    files = load_files(a.claims_dir)
    try:
        with driver.session() as s:
            live = {r["id"]: {"status": r["st"], "text": r["t"]} for r in s.run(
                "MATCH (c:Claim) RETURN c.claim_id AS id, c.status AS st, c.claim_text AS t").data()}
            changes, missing, not_accepted = plan(files, live)
            print(f"{len(files)} accepted claim files, {len(live)} Claim nodes")
            for cid, old, new in changes:
                print(f"CHANGE {cid}\n  graph: {old}\n  file:  {new}")
            if missing:
                print("no Claim node (skipped, not created):", ", ".join(missing))
            if not_accepted:
                print("node is not accepted (skipped):", ", ".join(not_accepted))
            if not changes:
                print("claim_text in the graph already equals the claim files: nothing to change")
            if not a.apply:
                print(f"DRY RUN: {len(changes)} would change. Re-run with --apply to write.")
                return
            if changes:
                with s.begin_transaction() as tx:
                    for cid, _, new in changes:
                        tx.run("MATCH (c:Claim {claim_id: $id, status: 'accepted'}) SET c.claim_text = $t",
                               id=cid, t=new).consume()
                    tx.commit()
            after = {r["id"]: r["t"] for r in s.run("MATCH (c:Claim) RETURN c.claim_id AS id, c.claim_text AS t").data()}
            bad = [cid for cid, _, new in changes if after.get(cid) != new]
            print(f"APPLIED {len(changes)} claim_text updates; still differing after re-read: {bad or 'none'}")
            if bad:
                sys.exit(1)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
