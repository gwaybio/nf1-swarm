#!/usr/bin/env python3
"""Time-in-graph prototype (issue 159): the graph as it stood by a publication year. READ-ONLY.

    uv run python scripts/graph_as_of.py [YEAR ...] [--json]      (default cutoffs 1995 2019 2020 2021)

as_of(year) rule, using only what the graph stores today:
  * a claim's year is its own source_year when the Claim node has one (DESIGN.md G2d: the node will carry
    source_date and source_year copied from the claim file). Today no Claim node has it, so the year falls back
    to the year of the Publication the claim is EXTRACTED_FROM. Once the nodes carry source_year the script uses
    it with no further edit. A claim with neither is reported as undated and is never counted.
  * a coalesced edge (an edge with claim_ids) is in the slice if at least one of its claim_ids belongs to
    a claim dated at or before the cutoff. Its claim slots in the slice are those claims only. Its first
    year is the earliest claim year on it. Positive and negative edges are separate, as in the graph.
  * a node is in the slice if a claim dated at or before the cutoff is linked to it by HAS_SUBJECT or
    HAS_OBJECT, or it is an endpoint of an edge in the slice.
  * an edge with an approval_date property and NO claims (no claim_ids, or an empty list) is dated by that
    date: its year is the year of the approval_date, and it appears in every slice from that year on. This is
    how a seed edge such as "Selumetinib TREATS Plexiform neurofibroma" (FDA approval 2020-04-10) enters the
    time view although no claim backs it. It is a different kind of date from a publication year, so the
    output marks these edges "dated by approval_date" and counts 0 claim slots for them. An edge that has
    claims is always dated by its claims, whatever else it carries.
  * all other seed edges and seed nodes have no claim and no approval_date, so they have no year. They are
    listed as "undated" and are NOT part of any slice.
This is a first-publication view (a claim is valid from the year it was published). It has no valid-time
end, no retraction and no supersession, so it cannot show a claim being replaced. That needs a claim event
model, which is out of scope here.

Writes nothing and changes no schema: one read transaction. NEO4J_PASSWORD must be in the environment
(no default); NEO4J_URI optionally overrides bolt://localhost:7687.
"""
import json
import os
import sys
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CUTOFFS = (1995, 2019, 2020, 2021)
NAME = "coalesce(x.name, x.symbol, x.hpo_id, x.nct_id, x.pmid)"
SKIP_EDGES = ("ABOUT", "EXTRACTED_FROM", "HAS_SUBJECT", "HAS_OBJECT")


def _name(var):
    return NAME.replace("x.", var + ".")


def load(tx):
    """Everything as_of needs, in one read. Returns plain dicts and lists."""
    claims = {r["id"]: r for r in tx.run(
        "MATCH (c:Claim) OPTIONAL MATCH (c)-[:EXTRACTED_FROM]->(p:Publication) "
        "RETURN c.claim_id AS id, c.status AS status, c.predicate AS predicate, "
        "p.pmid AS pmid, p.year AS year, c.source_year AS source_year").data()}
    edges = tx.run(
        f"MATCH (a)-[e]->(b) WHERE e.claim_ids IS NOT NULL OR e.approval_date IS NOT NULL "
        f"RETURN labels(a)[0] AS alabel, {_name('a')} AS a, type(e) AS type, "
        f"coalesce(e.result_polarity, 'positive') AS polarity, labels(b)[0] AS blabel, {_name('b')} AS b, "
        f"coalesce(e.claim_ids, []) AS claim_ids, toString(e.approval_date) AS approval_date").data()
    links = tx.run(
        f"MATCH (c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(n) "
        f"RETURN c.claim_id AS claim, labels(n)[0] AS label, {_name('n')} AS name").data()
    nodes_all = tx.run(
        f"MATCH (x) WHERE NOT x:Claim AND NOT x:Publication AND NOT x:Counter "
        f"RETURN labels(x)[0] AS label, {NAME} AS name").data()
    seed_edges = tx.run(
        f"MATCH (a)-[e]->(b) WHERE e.claim_ids IS NULL AND e.approval_date IS NULL AND NOT type(e) IN $skip "
        f"RETURN labels(a)[0] AS alabel, {_name('a')} AS a, type(e) AS type, labels(b)[0] AS blabel, {_name('b')} AS b",
        skip=list(SKIP_EDGES)).data()
    return {"claims": claims, "edges": edges, "links": links, "nodes_all": nodes_all, "seed_edges": seed_edges}


def _year(claims, cid):
    """The claim's own source_year if the node has one, else its Publication year ("year"), else None (undated)."""
    c = claims.get(cid)
    if not c:
        return None
    y = c.get("source_year")
    if y is None:
        y = c.get("year")
    return int(y) if y is not None else None


def as_of(year, data):
    """The slice of the graph for publication years <= year. data comes from load()."""
    claims = data["claims"]
    in_slice = {cid for cid in claims if _year(claims, cid) is not None and _year(claims, cid) <= year}
    undated_claims = sorted(cid for cid in claims if _year(claims, cid) is None)
    edges = []
    approval_nodes = set()
    for e in data["edges"]:
        ad = e.get("approval_date")
        if not e["claim_ids"] and ad:
            # no claim behind this edge: dated by its approval_date (year = first four characters of an ISO date)
            ay = int(ad[:4])
            if ay <= year:
                edges.append({"edge": f"{e['alabel']}:{e['a']} -{e['type']}[{e['polarity']}]-> {e['blabel']}:{e['b']}",
                              "slots_in_slice": 0, "slots_total": 0, "first_year": ay, "claim_ids": [],
                              "dated_by": "approval_date", "approval_date": ad})
                approval_nodes.add((e["alabel"], e["a"])); approval_nodes.add((e["blabel"], e["b"]))
            continue
        ys = [(_year(claims, cid), cid) for cid in e["claim_ids"]]
        dated = [(y, cid) for y, cid in ys if y is not None]
        slice_ids = sorted(cid for y, cid in dated if y <= year)
        if not slice_ids:
            continue
        edges.append({"edge": f"{e['alabel']}:{e['a']} -{e['type']}[{e['polarity']}]-> {e['blabel']}:{e['b']}",
                      "slots_in_slice": len(slice_ids), "slots_total": len(e["claim_ids"]),
                      "first_year": min(y for y, _ in dated), "claim_ids": slice_ids, "dated_by": "claims"})
    nodes = {(l["label"], l["name"]) for l in data["links"] if l["claim"] in in_slice}
    for e in data["edges"]:
        if any(c in in_slice for c in e["claim_ids"]):
            nodes.add((e["alabel"], e["a"])); nodes.add((e["blabel"], e["b"]))
    nodes |= approval_nodes
    return {"year": year, "claims": len(in_slice), "claim_ids": sorted(in_slice),
            "nodes": sorted(f"{l}:{n}" for l, n in nodes),
            "edges": sorted(edges, key=lambda x: (x["first_year"], x["edge"])),
            "claim_slots": sum(e["slots_in_slice"] for e in edges), "undated_claims": undated_claims}


def undated(data):
    """Seed material with no claim behind it: no year, so in no slice."""
    claimed = {(l["label"], l["name"]) for l in data["links"]}
    for e in data["edges"]:
        claimed.add((e["alabel"], e["a"])); claimed.add((e["blabel"], e["b"]))
    nodes = sorted(f"{n['label']}:{n['name']}" for n in data["nodes_all"] if (n["label"], n["name"]) not in claimed)
    edges = sorted(f"{e['alabel']}:{e['a']} -{e['type']}-> {e['blabel']}:{e['b']}" for e in data["seed_edges"])
    return {"nodes": nodes, "edges": edges}


def arc(data, drug="Selumetinib", disease="Plexiform neurofibroma"):
    """Every claim-backed edge between two nodes, with the year of each claim, plus the seed edges between them.
    Also shows, for each claim, the predicate in claims/accepted (when it differs from the edge type) because the
    graph can lag the claim files while a migration is held."""
    claims = data["claims"]
    out = {"edges": [], "seed_edges": [], "notes": []}
    for e in data["edges"]:
        if e["a"] == drug and e["b"] == disease:
            per = []
            for cid in e["claim_ids"]:
                f = ROOT / "claims" / "accepted" / f"{cid}.json"
                pred = None
                if f.exists():
                    t = json.loads(f.read_text()).get("semantic_triple")
                    pred = t["predicate"] if t else "claim_only"
                per.append({"claim": cid, "year": _year(claims, cid), "claim_file_predicate": pred})
            out["edges"].append({"type": e["type"], "polarity": e["polarity"], "claims": per,
                                 "approval_date": e.get("approval_date")})
    for e in data["seed_edges"]:
        if e["a"] == drug and e["b"] == disease:
            out["seed_edges"].append(e["type"])
    return out


def connect():
    pw = os.environ.get("NEO4J_PASSWORD")
    if not pw:
        sys.exit("NEO4J_PASSWORD is not set in the environment. Not using a default. Stopping.")
    return GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://localhost:7687"), auth=("neo4j", pw))


def main(argv):
    as_json = "--json" in argv
    cutoffs = [int(a) for a in argv if a.isdigit()] or list(DEFAULT_CUTOFFS)
    driver = connect()
    try:
        with driver.session() as s:
            data = s.execute_read(load)          # one read transaction, nothing is written
    finally:
        driver.close()
    result = {"slices": [as_of(y, data) for y in cutoffs], "undated": undated(data), "arc": arc(data)}
    if as_json:
        print(json.dumps(result, indent=2))
        return
    prev = set()
    for s in result["slices"]:
        print(f"\n=== as of {s['year']}: {s['claims']} claims, {len(s['nodes'])} nodes, {len(s['edges'])} edges, "
              f"{s['claim_slots']} claim slots ===")
        print("  nodes:", "; ".join(s["nodes"]) or "(none)")
        for e in s["edges"]:
            new = "" if e["edge"] in prev else "  [new]"
            if e["dated_by"] == "approval_date":
                print(f"  edge {e['edge']}  dated by approval_date {e['approval_date']}, no claim slots  first {e['first_year']}{new}")
            else:
                print(f"  edge {e['edge']}  slots {e['slots_in_slice']}/{e['slots_total']}  first {e['first_year']}{new}")
        prev = {e["edge"] for e in s["edges"]}
        if s["undated_claims"]:
            print("  undated claims (not counted):", ", ".join(s["undated_claims"]))
    u = result["undated"]
    print(f"\n=== undated, no claim behind it (in no slice): {len(u['nodes'])} nodes, {len(u['edges'])} edges ===")
    for x in u["nodes"]: print("  node", x)
    for x in u["edges"]: print("  edge", x)
    print("\n=== arc: Selumetinib to Plexiform neurofibroma ===")
    a = result["arc"]
    for e in a["edges"]:
        years = sorted({c["year"] for c in e["claims"] if c["year"] is not None})
        if not e["claims"] and e.get("approval_date"):
            print(f"  {e['type']}[{e['polarity']}]: no claims, dated by approval_date {e['approval_date']}")
            continue
        print(f"  {e['type']}[{e['polarity']}]: {len(e['claims'])} claim slots, years {years}, first {years[0] if years else None}")
        diff = sorted({c["claim_file_predicate"] for c in e["claims"] if c["claim_file_predicate"] != e["type"]})
        if diff:
            print(f"    the graph lags the claim files (a held migration). Per claims/accepted, these claims say:")
            by = {}
            for c in e["claims"]:
                by.setdefault(c["claim_file_predicate"], []).append(f"{c['claim']} ({c['year']})")
            for pred, cl in sorted(by.items(), key=lambda kv: str(kv[0])):
                print(f"      {pred}: {', '.join(cl)}")
            if e["type"] not in by:
                print(f"      so once that migration is applied the {e['type']} edge has NO supporting claim")
    for t in a["seed_edges"]:
        print(f"  {t}: seed edge, no claim behind it, no year")
    if not a["edges"] and not a["seed_edges"]:
        print("  no edge between these nodes")
    m = arc(data, drug="Mirdametinib")
    print("\n=== arc: Mirdametinib to Plexiform neurofibroma ===")
    for e in m["edges"]:
        print(f"  {e['type']}[{e['polarity']}]: " + (f"no claims, dated by approval_date {e['approval_date']}" if not e["claims"] else f"{len(e['claims'])} claim slots"))
    if not m["edges"]:
        print("  no edge between these nodes")


if __name__ == "__main__":
    main(sys.argv[1:])
