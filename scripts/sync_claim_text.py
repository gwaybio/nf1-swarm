#!/usr/bin/env python3
"""Sync claim_text from claims/accepted/*.json onto the live Claim nodes. Dry run by default.

    uv run python scripts/sync_claim_text.py            # report what would change, writes nothing
    uv run python scripts/sync_claim_text.py --apply    # write it

WHY THIS EXISTS
  Each accepted claim lives in two places: the JSON file in claims/accepted/ (the source of truth, edited by
  Rey and Dirk during curation) and a Claim node in Neo4j (what queries and the knowledge graph read).
  The graph copy is written once, by a migration, when the claim is accepted. Nothing updates it when the
  claim file is edited afterwards. So whenever curation rewords a claim, the graph keeps the old wording.
  This really happened: six accepted claims had drifted (C0001 had its pre-reprocessing wording, and C0009
  said 35 of 50 patients where the file says 34 of 50). This script finds that drift and fixes it, so the
  graph and the claim files say the same thing.

WHAT IT DOES
  For every accepted claim file it compares claim_text with the Claim node that has the same claim_id.
  Dry run (default) prints each difference and writes nothing. --apply updates the differing nodes in one
  transaction and then re-reads them to confirm.

WHAT IT DELIBERATELY DOES NOT DO (the scope Gregory approved)
  * Only claim_text. Never edges, triples (subject/predicate/object), notes, evidence fields or any other
    property. Those are handled by the migrations and the generator, which have their own review.
  * Only accepted claims: the file status AND the node status must both be accepted.
  * It never creates a node. A claim file with no Claim node in the graph is reported and skipped,
    because creating nodes is the writer's job (knowledge_graph/KIM_GUIDE.md), not a text sync.

SAFETY
  NEO4J_PASSWORD must be in the environment and there is no default, so a missing credential stops the
  script instead of guessing. NEO4J_URI optionally overrides bolt://localhost:7687.
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_files(claims_dir):
    """Read the claim files and keep only accepted ones: {claim_id: claim_text}. Rejected or pending claims
    never reach the graph, so they are ignored here."""
    out = {}
    for f in sorted(glob.glob(str(Path(claims_dir) / "*.json"))):
        j = json.loads(Path(f).read_text())
        if j.get("status") == "accepted":
            out[j["claim_id"]] = j["claim_text"]
    return out


def plan(files, live):
    """Decide what to change, without touching the database (so it can be unit tested).
    files: {id: text} from accepted claim files. live: {id: {'status','text'}} from the graph.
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
            # one read of every Claim node: id, status, current text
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
            # default is a dry run: report and stop before any write
            if not a.apply:
                print(f"DRY RUN: {len(changes)} would change. Re-run with --apply to write.")
                return
            if changes:
                # one transaction: either every text is updated or none. The MATCH repeats status accepted
                # so a node that is not accepted can never be changed even if the plan was stale.
                with s.begin_transaction() as tx:
                    for cid, _, new in changes:
                        tx.run("MATCH (c:Claim {claim_id: $id, status: 'accepted'}) SET c.claim_text = $t",
                               id=cid, t=new).consume()
                    tx.commit()
            # re-read from the database to prove the writes landed (not just that no error was raised)
            after = {r["id"]: r["t"] for r in s.run("MATCH (c:Claim) RETURN c.claim_id AS id, c.claim_text AS t").data()}
            bad = [cid for cid, _, new in changes if after.get(cid) != new]
            print(f"APPLIED {len(changes)} claim_text updates; still differing after re-read: {bad or 'none'}")
            if bad:
                sys.exit(1)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
