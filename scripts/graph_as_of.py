#!/usr/bin/env python3
"""Time-in-graph slicing logic (issue 159): pure `as_of(year)` / `undated()` / `arc()` helpers.

Live temporal queries (`as_of_year`) are now served by `scripts/mcp_oracle.py` over LadybugDB.
This module preserves the pure synthetic slicing helpers tested by `tests/test_graph_as_of.py`
while `.hermes/` references are updated in the separate harness PR.
"""
import sys

DEFAULT_CUTOFFS = (1995, 2019, 2020, 2021)
NAME = "coalesce(x.name, x.symbol, x.hpo_id, x.nct_id, x.pmid, x.id)"   # an entity built with its id only has none of the first five
SKIP_EDGES = ("ABOUT", "EXTRACTED_FROM", "HAS_SUBJECT", "HAS_OBJECT")


def _name(var):
    return NAME.replace("x.", var + ".")


def load(tx):
    """Everything as_of needs, in one read. Returns plain dicts and lists."""
    claims = {r["id"]: r for r in tx.run(
        "MATCH (c:Claim) OPTIONAL MATCH (c)-[:EXTRACTED_FROM]->(p:Publication) "
        "RETURN c.claim_id AS id, c.status AS status, "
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
    """Every claim-backed edge between two nodes, with the year of each claim, plus the seed edges between them."""
    claims = data["claims"]
    out = {"edges": [], "seed_edges": [], "notes": []}
    for e in data["edges"]:
        if e["a"] == drug and e["b"] == disease:
            per = [{"claim": cid, "year": _year(claims, cid)} for cid in e["claim_ids"]]
            out["edges"].append({"type": e["type"], "polarity": e["polarity"], "claims": per,
                                 "approval_date": e.get("approval_date")})
    for e in data["seed_edges"]:
        if e["a"] == drug and e["b"] == disease:
            out["seed_edges"].append(e["type"])
    return out


def main(argv):
    sys.exit(
        "scripts/graph_as_of.py CLI is retired; use scripts/mcp_oracle.py "
        "(search_claims / get_entity_neighborhood with as_of_year) over LadybugDB."
    )


if __name__ == "__main__":
    main(sys.argv[1:])
