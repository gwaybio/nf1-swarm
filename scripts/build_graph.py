#!/usr/bin/env python3
"""Build the knowledge graph from the seeds and claims/accepted/*.json (DESIGN.md G1, G9; issue 218, step 2).

    NEO4J_URI=bolt://localhost:7688 NEO4J_PASSWORD=... uv run python scripts/build_graph.py [--apply] [--schema] [--check]

The claim files are the source of truth. A run REPLACES the whole graph content (every node except the Counter nodes)
inside ONE transaction, then checks what it built against the files, and commits only with --apply and only when
every check passes. Without --apply the transaction is rolled back, so a plain run is a dry run. It is deterministic:
files are read in sorted order, lists are sorted and nothing carries a time stamp, so two runs on one commit build
one graph.

What is built (DESIGN.md B5):
  * the seed files, executed as they are (knowledge-graph/seeds/0*.cypher, entities keyed by CURIE in `id`, G3a);
  * an entity node for every identifier in a claim's related_nodes, merged on `id` (so a seed node is reused). Its name
    (symbol for a Gene) comes from the seed node, else knowledge-graph/seeds/entity_names.csv, else the node is created
    with its id only and printed. A missing name never blocks a claim;
  * a Publication per source paper, keyed by the bare PMID and DOI;
  * a Claim node per accepted claim carrying exactly the properties node_schemas.yaml lists for Claim (copied from the
    file), reinforced_by and contradicted_by (PMID lists from literature_history), EXTRACTED_FROM to its Publication, and
    a HAS_SUBJECT or HAS_OBJECT link to every entity in related_nodes, of the type the file gives (G2c);
  * for a claim WITH a triple, one summary edge typed by the predicate between subject and object, merged on subject,
    predicate, object and result_polarity, carrying claim_ids and first_reported (the earliest source_date among its
    claims). A claim WITHOUT a triple has no edge (G4). Every edge of a type in edge_constraints.yaml, seed edges
    included, gets that type's biolink_predicate and qualifier slots, and every edge between entities that lacks a
    result_polarity gets 'positive' (the default). The seed `approval_date` edges stay as they are.
  * no ABOUT edge, no graph_representation, no flattened triple on the Claim node, no versioning.
Counter nodes are kept defensively for legacy/CI compatibility (scripts/reserve_claim_id.py now uses a local
file-locked counter under <git-common-dir>); each is raised to the highest id found in the claim folders
(accepted, rejected, pending), never lowered.

--schema (with --apply) first runs knowledge-graph/schema/*.cypher (drops the old name/symbol constraints, creates the id ones).
--check builds in a rolled-back transaction and exits 1 if the running graph differs from a fresh build.
--schema-only runs the schema files alone (committed, no build) and prints what it dropped, created and kept.
--apply and --schema-only on the live bolt port (7687) also need NF1_BUILD_LIVE=1 in the environment: the rehearsal runs on a scratch instance.
Closing open [DIRK] paper issues is handled nightly by .github/workflows/daily-health.yml via
scripts/close_graphed_issues.py. Pass --close-issues with live --apply for a manual one-off close
(--no-close-issues is kept as a backward-compatible no-op).
NEO4J_URI and NEO4J_PASSWORD must both be in the environment, neither has a default: a plain run with nothing set touches no
database, not even in a rolled-back dry run. The live graph is bolt://localhost:7687.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SPECS = ROOT / "scientific-governance" / "scientific-claim-rules"
LINK_TYPES = ("HAS_SUBJECT", "HAS_OBJECT")
COMPUTED = ("reinforced_by", "contradicted_by")        # taken from literature_history, not copied
STALE_NODE_PROPS = ("extracted_by", "extraction_date", "curation_date", "curated_by", "graph_representation")
BATCH_SIZE = 2000


def _chunks(rows, size=None):
    if size is None:
        size = BATCH_SIZE
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


class BuildError(Exception):
    pass


# ---------------------------------------------------------------------------------------------------- inputs
def split_statements(path):
    """Split a Cypher file into statements on semicolons, dropping // comment lines."""
    out = []
    for chunk in Path(path).read_text().split(";"):
        s = "\n".join(l for l in chunk.split("\n") if not l.strip().startswith("//")).strip()
        if s:
            out.append(s)
    return out


def schema_names(session):
    """Names of the constraints and of the non-lookup indexes in the database (a uniqueness constraint also owns an index)."""
    return {"constraints": {r["name"] for r in session.run("SHOW CONSTRAINTS YIELD name").data()},
            "indexes": {r["name"] for r in session.run("SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP'").data()}}


def _validator():
    p = ROOT / "scientific-governance" / "claim-validation-harness" / "claim_validator.py"
    spec = importlib.util.spec_from_file_location("claim_validator", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _assertion_graph():
    p = Path(__file__).resolve().parent / "assertion_graph.py"
    spec = importlib.util.spec_from_file_location("nf1_assertion_graph", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_inputs(root=ROOT, validate=True):
    root = Path(root)
    node_schemas = yaml.safe_load((SPECS / "node_schemas.yaml").read_text())["node_schemas"]
    edge_types = yaml.safe_load((SPECS / "edge_constraints.yaml").read_text())["edge_types"]
    claims = []
    for f in sorted((root / "claims" / "accepted").glob("*.json")):
        j = json.loads(f.read_text())
        if j.get("status") != "accepted":
            raise BuildError(f"{f.name}: status is {j.get('status')!r}, only accepted claims enter the graph (G5a)")
        if j.get("claim_id") != f.stem:
            raise BuildError(f"{f.name}: claim_id {j.get('claim_id')!r} does not match the file name")
        claims.append(j)
    if validate:
        v = _validator()
        schema, contract, rubric, edge_constraints = v.load_specs()
        bad = []
        for f in sorted((root / "claims" / "accepted").glob("*.json")):
            ok, errors = v.validate_file(f, schema, contract, rubric, edge_constraints)
            if not ok:
                bad.append(f"{f.name}: {errors}")
        if bad:
            raise BuildError("claim files that do not validate:\n  " + "\n  ".join(bad))
    names = {}
    csv_path = root / "knowledge-graph" / "seeds" / "entity_names.csv"
    if csv_path.exists():
        with open(csv_path, newline="") as fh:
            for row in csv.DictReader(fh):
                if row["name"].strip():
                    names[row["id"]] = row["name"].strip()
    assertions = _assertion_graph().load_accepted_assertions(root / "assertions" / "accepted")
    return {"root": root, "node_schemas": node_schemas, "edge_types": edge_types, "claims": claims, "names": names,
            "seeds": sorted((root / "knowledge-graph" / "seeds").glob("0*.cypher")), "counters": counter_floor(root),
            "assertions": assertions}


def counter_floor(root):
    """Highest claim id and rejection id in the claim folders, for the two Counter nodes.

    Only structured places count: a file name C####+ or R####+ (4 or more digits), a claim's own claim_id field, and a pending claim's
    resurrected_from field. Free text never counts, because it holds ontology ids such as NCIT:C9030 that look like
    claim ids. Counters are only ever raised to this floor, never lowered."""
    top = {"claim_id": 0, "rejection_id": 0}
    one = re.compile(r"(C|R)(\d{4,})")
    for sub in ("accepted", "rejected", "pending", "secondary"):
        sub_dir = Path(root) / "claims" / sub
        if not sub_dir.is_dir():
            continue
        for f in sorted(sub_dir.glob("*.json")):
            found = [f.stem]
            try:
                data = json.loads(f.read_text())
            except ValueError:
                data = None
            if isinstance(data, dict):
                found += [data.get("claim_id"), data.get("resurrected_from")]
            for v in found:
                m = one.fullmatch(v) if isinstance(v, str) else None
                if m:
                    key = "claim_id" if m.group(1) == "C" else "rejection_id"
                    top[key] = max(top[key], int(m.group(2)))
    return top


# ---------------------------------------------------------------------------------------------------- plan (no database)
def bare(value, prefix):
    return value[len(prefix):] if value and value.startswith(prefix) else value


def make_plan(inp):
    """Everything the build writes, computed from the files alone. Raises BuildError on a file that cannot be built."""
    ns, et = inp["node_schemas"], inp["edge_types"]
    entity_labels = {l for l, s in ns.items() if "id" in s.get("required", [])}
    claim_fields = list(ns["Claim"]["required"]) + list(ns["Claim"]["optional"])
    errors, entities, pubs, claims, edges = [], {}, {}, [], defaultdict(list)
    for c in inp["claims"]:
        cid, t = c["claim_id"], c.get("semantic_triple")
        links = []
        for r in c["related_nodes"]:
            label, ident, lt = r["label"], r["identifier"], r["edge_type"]
            if label not in entity_labels:
                errors.append(f"{cid}: related node {ident} has label {label!r}, not an entity label")
            if lt not in LINK_TYPES:
                errors.append(f"{cid}: related node {ident} has edge_type {lt!r}")
            if entities.setdefault(ident, label) != label:
                errors.append(f"{cid}: {ident} is {label} here and {entities[ident]} elsewhere")
            links.append((lt, ident))
        if t:
            ids = {(lt, i) for lt, i in links}
            if ("HAS_SUBJECT", t["subject_id"]) not in ids or ("HAS_OBJECT", t["object_id"]) not in ids:
                errors.append(f"{cid}: the triple's subject and object are not both in related_nodes with HAS_SUBJECT and HAS_OBJECT")
            if sum(1 for lt, _ in links if lt == "HAS_SUBJECT") != 1:
                errors.append(f"{cid}: a claim with a triple needs exactly one HAS_SUBJECT link")
            pol = t.get("result_polarity") or "positive"
            if t["predicate"] not in et or not et[t["predicate"]].get("biolink_predicate"):
                errors.append(f"{cid}: predicate {t['predicate']} is not a typed edge in edge_constraints.yaml")
            else:
                s_label, o_label = entities.get(t["subject_id"]), entities.get(t["object_id"])
                spec = et[t["predicate"]]
                if s_label not in spec["from"] or o_label not in spec["to"]:
                    errors.append(f"{cid}: {t['predicate']} from {s_label} to {o_label} is outside edge_constraints.yaml")
            edges[(t["subject_id"], t["predicate"], t["object_id"], pol)].append((cid, c["source_date"]))
        elif any(lt == "HAS_SUBJECT" for lt, _ in links):
            errors.append(f"{cid}: a claim with no triple has a HAS_SUBJECT link")
        props = {k: c[k] for k in claim_fields if k in c and c[k] is not None and k not in COMPUTED}
        lit = c.get("literature_history") or []
        props["reinforced_by"] = [e["pmid"] for e in lit if e["event"] == "reinforced_by"]
        props["contradicted_by"] = [e["pmid"] for e in lit if e["event"] == "contradicted_by"]
        pmid = bare(c.get("source_pmid"), "PMID:")
        if not pmid:
            errors.append(f"{cid}: no source_pmid")
        else:
            p = pubs.setdefault(pmid, {"pmid": pmid})
            for key, val in (("doi", bare(c.get("source_doi"), "DOI:")), ("title", c.get("source_title")), ("year", c.get("source_year"))):
                if val is None:
                    continue
                if p.setdefault(key, val) != val:
                    errors.append(f"{cid}: Publication {pmid} {key} is {val!r} here and {p[key]!r} in another claim")
        claims.append({"claim_id": cid, "props": props, "pmid": pmid, "links": sorted(links), "triple": bool(t)})
    if errors:
        raise BuildError("\n".join(errors))
    summary = []
    for (s, pred, o, pol), members in sorted(edges.items()):
        summary.append({"subject": s, "predicate": pred, "object": o, "polarity": pol, "slabel": entities[s], "olabel": entities[o],
                        "claim_ids": sorted(m[0] for m in members), "first_reported": min(m[1] for m in members)})
    assertion_plan = _assertion_graph().make_assertion_plan(inp.get("assertions") or [])
    return {"entities": dict(sorted(entities.items())), "publications": dict(sorted(pubs.items())), "claims": claims,
            "edges": summary, "entity_labels": entity_labels, "edge_types": et, "names": inp["names"],
            "counters": inp["counters"], "seed_files": inp["seeds"], "assertion_plan": assertion_plan}


# ---------------------------------------------------------------------------------------------------- database
def name_key(label):
    return "symbol" if label == "Gene" else "name"


def apply_plan(tx, plan):
    """Replace the graph content with the plan. Returns the report dict. Runs inside the caller's transaction."""
    run = lambda q, **k: tx.run(q, **k).consume()
    rep = {"names": {"seed": 0, "table": 0, "id only": []}}
    run("MATCH (n) WHERE NOT n:Counter DETACH DELETE n")
    for f in plan["seed_files"]:
        for s in split_statements(f):
            run(s)
    # result_polarity defaults to positive (the spec default) on every edge between entities that lacks it, so a seed edge
    # a claim also supports is the same edge as the claim's summary edge (merged on polarity), never a second one.
    run("MATCH ()-[r]->() WHERE NOT type(r) IN ['HAS_SUBJECT', 'HAS_OBJECT', 'EXTRACTED_FROM'] AND r.result_polarity IS NULL SET r.result_polarity = 'positive'")
    for name, floor in plan["counters"].items():
        run("MERGE (c:Counter {name: $n}) ON CREATE SET c.value = 0", n=name)
        run("MATCH (c:Counter {name: $n}) SET c.value = CASE WHEN c.value >= $v THEN c.value ELSE $v END", n=name, v=floor)
    existing = {r["id"]: (r["label"], r["name"]) for r in tx.run(
        "MATCH (n) WHERE n.id IS NOT NULL RETURN n.id AS id, labels(n)[0] AS label, coalesce(n.name, n.symbol) AS name").data()}
    entity_groups = defaultdict(list)
    for ident, label in plan["entities"].items():
        if ident in existing:
            if existing[ident][0] != label:
                raise BuildError(f"{ident}: claims say {label}, the seeds hold {existing[ident][0]}")
            if existing[ident][1]:
                rep["names"]["seed"] += 1
                continue
        nm = plan["names"].get(ident)
        if nm:
            entity_groups[(label, True)].append({"id": ident, "name": nm})
            rep["names"]["table"] += 1
        else:
            entity_groups[(label, False)].append({"id": ident})
            rep["names"]["id only"].append((ident, label))
    for (label, has_name), rows in sorted(entity_groups.items()):
        if has_name:
            q = f"UNWIND $rows AS row MERGE (n:{label} {{id: row.id}}) SET n.{name_key(label)} = row.name"
        else:
            q = f"UNWIND $rows AS row MERGE (n:{label} {{id: row.id}})"
        for chunk in _chunks(rows):
            run(q, rows=chunk)
    pub_rows = [
        {"pmid": p["pmid"], "props": {k: v for k, v in p.items() if k != "pmid"}}
        for p in plan["publications"].values()
    ]
    for chunk in _chunks(pub_rows):
        run("UNWIND $rows AS row MERGE (p:Publication {pmid: row.pmid}) SET p += row.props", rows=chunk)
    claim_rows = [{"props": c["props"]} for c in plan["claims"]]
    for chunk in _chunks(claim_rows):
        run("UNWIND $rows AS row CREATE (c:Claim) SET c = row.props", rows=chunk)
    extracted_rows = [{"claim_id": c["claim_id"], "pmid": c["pmid"]} for c in plan["claims"]]
    for chunk in _chunks(extracted_rows):
        run(
            "UNWIND $rows AS row MATCH (c:Claim {claim_id: row.claim_id}), (p:Publication {pmid: row.pmid}) CREATE (c)-[:EXTRACTED_FROM]->(p)",
            rows=chunk,
        )
    link_groups = defaultdict(list)
    entities = plan["entities"]
    for c in plan["claims"]:
        cid = c["claim_id"]
        for lt, ident in c["links"]:
            link_groups[(lt, entities[ident])].append({"claim_id": cid, "eid": ident})
    for (lt, elabel), rows in sorted(link_groups.items()):
        q = f"UNWIND $rows AS row MATCH (c:Claim {{claim_id: row.claim_id}}), (e:{elabel} {{id: row.eid}}) CREATE (c)-[:{lt}]->(e)"
        for chunk in _chunks(rows):
            run(q, rows=chunk)
    edge_groups = defaultdict(list)
    for e in plan["edges"]:
        edge_groups[(e["slabel"], e["predicate"], e["olabel"])].append({
            "subject": e["subject"],
            "object": e["object"],
            "polarity": e["polarity"],
            "claim_ids": e["claim_ids"],
            "first_reported": e["first_reported"],
        })
    for (sl, pred, ol), rows in sorted(edge_groups.items()):
        q = (
            f"UNWIND $rows AS row MATCH (a:{sl} {{id: row.subject}}), (b:{ol} {{id: row.object}}) "
            f"MERGE (a)-[r:{pred} {{result_polarity: row.polarity}}]->(b) "
            "SET r.claim_ids = row.claim_ids, r.first_reported = row.first_reported"
        )
        for chunk in _chunks(rows):
            run(q, rows=chunk)
    for pred, spec in plan["edge_types"].items():
        if spec.get("biolink_predicate") and pred not in LINK_TYPES:
            props = {"biolink_predicate": spec["biolink_predicate"], **(spec.get("qualifier_slots") or {})}
            run(f"MATCH ()-[r:{pred}]->() SET r += $props", props=props)
    assertion_plan = plan.get("assertion_plan")
    if assertion_plan and assertion_plan.get("nodes"):
        rep["assertions"] = _assertion_graph().apply_assertion_plan_neo4j(tx, assertion_plan)
    return rep


def _scalar(tx, q, **k):
    return tx.run(q, **k).single()[0]


def verify(tx, plan):
    """(name, ok, detail) for every check of the built graph against the plan. The plan is computed from the files."""
    res = []
    add = lambda n, ok, d="": res.append((n, bool(ok), d))
    n_claims = len(plan["claims"])
    add("Claim nodes equal accepted files", _scalar(tx, "MATCH (c:Claim) RETURN count(c)") == n_claims, f"{n_claims}")
    got_claims = {
        r["id"]: r["p"]
        for r in tx.run("MATCH (c:Claim) RETURN c.claim_id AS id, properties(c) AS p").data()
    }
    want_claims = {c["claim_id"]: c["props"] for c in plan["claims"]}
    bad = sum(got_claims.get(cid) != props for cid, props in want_claims.items())
    add("every Claim node holds exactly the schema properties of its file", bad == 0, f"{bad} differ")
    n_links = sum(len(c["links"]) for c in plan["claims"])
    add("HAS_SUBJECT + HAS_OBJECT links equal related_nodes entries", _scalar(tx, "MATCH (:Claim)-[r:HAS_SUBJECT|HAS_OBJECT]->() RETURN count(r)") == n_links, f"{n_links}")
    add("one EXTRACTED_FROM per claim", _scalar(tx, "MATCH (:Claim)-[r:EXTRACTED_FROM]->(:Publication) RETURN count(r)") == n_claims)
    add("Publication nodes equal source papers", _scalar(tx, "MATCH (p:Publication) RETURN count(p)") == len(plan["publications"]), f"{len(plan['publications'])}")
    add("no ABOUT edge", _scalar(tx, "MATCH ()-[r]->() WHERE type(r) = 'ABOUT' RETURN count(r)") == 0)
    add("no stale property on any node", _scalar(
        tx, "MATCH (n) UNWIND keys(n) AS k WITH k WHERE k IN $stale OR k IN ['subject','subject_id','object','object_id','predicate'] RETURN count(*)",
        stale=list(STALE_NODE_PROPS)) == 0)
    claims_by_edge = {}
    for r in tx.run("MATCH (a)-[e]->(b) WHERE e.claim_ids IS NOT NULL RETURN a.id AS s, type(e) AS t, e.result_polarity AS p, b.id AS o, e.claim_ids AS ids, e.first_reported AS fr").data():
        claims_by_edge[(r["s"], r["t"], r["o"], r["p"])] = (r["ids"], r["fr"])
    want = {(e["subject"], e["predicate"], e["object"], e["polarity"]): (e["claim_ids"], e["first_reported"]) for e in plan["edges"]}
    add("summary edges carry exactly the claims that produce them", claims_by_edge == want, f"{len(want)} edges")
    with_triple = {c["claim_id"] for c in plan["claims"] if c["triple"]}
    listed = {cid for ids, _ in claims_by_edge.values() for cid in ids}
    add("a claim with no triple is on no edge", listed == with_triple)
    add("no duplicate entity id", _scalar(tx, "MATCH (n) WHERE n.id IS NOT NULL WITH n.id AS i, count(*) AS k WHERE k > 1 RETURN count(*)") == 0)
    add("no duplicate edge on (subject, type, object, polarity)", _scalar(
        tx, "MATCH (a)-[e]->(b) WHERE NOT type(e) IN ['HAS_SUBJECT', 'HAS_OBJECT', 'CITES_CLAIM', 'SUPERSEDES'] WITH a, b, type(e) AS t, e.result_polarity AS p, count(*) AS k WHERE k > 1 RETURN count(*)") == 0)
    add("every edge between entities has a result_polarity", _scalar(
        tx, "MATCH ()-[r]->() WHERE NOT type(r) IN ['HAS_SUBJECT', 'HAS_OBJECT', 'EXTRACTED_FROM', 'CITES_CLAIM', 'SUPERSEDES'] AND r.result_polarity IS NULL RETURN count(r)") == 0)
    add("every entity node has an id", _scalar(tx, "MATCH (n) WHERE NOT n:Claim AND NOT n:Publication AND NOT n:Counter AND n.id IS NULL RETURN count(n)") == 0)
    ctr = {r["n"]: r["v"] for r in tx.run("MATCH (c:Counter) RETURN c.name AS n, c.value AS v").data()}
    add("counters at or above the highest id in the claim folders", all(ctr.get(k, -1) >= v for k, v in plan["counters"].items()), str(ctr))
    return res


def canonical(tx):
    """The whole graph as sorted JSON strings (nodes, then relationships), independent of Neo4j's internal ids."""
    j = lambda x: json.dumps(x, sort_keys=True, default=str)
    nodes = tx.run("MATCH (n) RETURN labels(n) AS l, properties(n) AS p").data()
    rels = tx.run("MATCH (a)-[e]->(b) RETURN labels(a) AS al, properties(a) AS ap, type(e) AS t, properties(e) AS ep, labels(b) AS bl, properties(b) AS bp").data()
    return {"nodes": sorted(j([sorted(n["l"]), n["p"]]) for n in nodes),
            "rels": sorted(j([sorted(r["al"]), r["ap"], r["t"], r["ep"], sorted(r["bl"]), r["bp"]]) for r in rels)}


def counts(tx):
    r = lambda q: {x["k"]: x["n"] for x in tx.run(q).data()}
    return {"nodes by label": r("MATCH (n) RETURN labels(n)[0] AS k, count(*) AS n ORDER BY k"),
            "relationships by type": r("MATCH ()-[e]->() RETURN type(e) AS k, count(*) AS n ORDER BY k"),
            "total": tx.run("MATCH (n) WITH count(n) AS nodes MATCH ()-[e]->() RETURN nodes, count(e) AS edges").single().data()}


def print_report(plan, rep, checks, cnt):
    print(f"built from {len(plan['claims'])} accepted claim files and {len(plan['seed_files'])} seed files")
    print("entity names: from the seeds", rep["names"]["seed"], "| from entity_names.csv", rep["names"]["table"], "| id only", len(rep["names"]["id only"]))
    for label, n in sorted(Counter(l for _, l in rep["names"]["id only"]).items()):
        print(f"  id only, {label}: {n}")
    by_label = defaultdict(list)
    for ident, label in rep["names"]["id only"]:
        by_label[label].append(ident)
    for label, ids in sorted(by_label.items()):
        print(f"    {label}: " + " ".join(ids))
    for k, v in cnt.items():
        print(f"{k}: {v}")
    print("summary edges:", len(plan["edges"]), "| claims with a triple:", sum(c["triple"] for c in plan["claims"]), "| claim-only:", sum(not c["triple"] for c in plan["claims"]))
    for name, ok, detail in checks:
        print(f"  {'OK  ' if ok else 'FAIL'} {name}" + (f" ({detail})" if detail and not ok else ""))


# ---------------------------------------------------------------------------------------------------- command line
def connect():
    from neo4j import GraphDatabase
    pw = os.environ.get("NEO4J_PASSWORD")
    if not pw:
        sys.exit("NEO4J_PASSWORD is not set in the environment. There is no default, nothing was done.")
    uri = os.environ.get("NEO4J_URI")
    if not uri:
        sys.exit("NEO4J_URI is not set. There is no default, so a plain run never touches the live graph. Nothing was done.")
    try:
        d = GraphDatabase.driver(uri, auth=("neo4j", pw))
        d.verify_connectivity()
    except Exception as e:                                           # an auth failure ends the run, no retry
        sys.exit(f"cannot connect to {uri}: {e}")
    return d, uri


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="commit (default: build, check, roll back)")
    ap.add_argument("--schema", action="store_true", help="with --apply: run knowledge-graph/schema/*.cypher first")
    ap.add_argument("--check", action="store_true", help="exit 1 if the running graph differs from a fresh build (rolled back)")
    ap.add_argument("--schema-only", action="store_true", help="run knowledge-graph/schema/*.cypher and nothing else (committed, no build), and list what it dropped and created")
    ap.add_argument("--close-issues", action="store_true", help="with live --apply: opt in to closing graphed [DIRK] GitHub issues")
    ap.add_argument("--no-close-issues", action="store_true", help="(deprecated no-op; kept for backward compatibility)")
    a = ap.parse_args(argv)
    if a.schema_only and (a.apply or a.schema or a.check):
        ap.error("--schema-only runs alone: do not combine it with --apply, --schema or --check")
    try:
        plan = make_plan(load_inputs())
    except BuildError as e:
        sys.exit(f"cannot build:\n{e}")
    if not os.environ.get("NEO4J_URI"):
        sys.exit("NEO4J_URI is not set. There is no default, so a plain run never touches the live graph. Nothing was done.")
    if (a.apply or a.schema_only) and os.environ["NEO4J_URI"].rstrip("/").endswith(":7687") and os.environ.get("NF1_BUILD_LIVE") != "1":
        sys.exit("--apply and --schema-only on the live port 7687 need NF1_BUILD_LIVE=1. Rehearse on the scratch instance first. Nothing was done.")
    d, uri = connect()
    if a.schema_only:
        print(f"target {uri}  mode: SCHEMA ONLY (committed, no build)")
        with d.session() as s:
            before = schema_names(s)
            for f in sorted((ROOT / "knowledge-graph" / "schema").glob("*.cypher")):
                for st in split_statements(f):
                    s.run(st).consume()
                print("schema:", f.name)
            after = schema_names(s)
        for kind in ("constraints", "indexes"):
            print(f"{kind} before {len(before[kind])}, after {len(after[kind])}")
            print(f"  dropped: {sorted(before[kind] - after[kind])}")
            print(f"  created: {sorted(after[kind] - before[kind])}")
            print(f"  kept:    {sorted(before[kind] & after[kind])}")
        return 0
    print(f"target {uri}  mode: {'APPLY (commit)' if a.apply else 'check (rolled back)' if a.check else 'dry run (rolled back)'}")
    with d.session() as s:
        if a.apply and a.schema:
            for f in sorted((ROOT / "knowledge-graph" / "schema").glob("*.cypher")):
                for st in split_statements(f):
                    s.run(st).consume()
                print("schema:", f.name)
        tx = s.begin_transaction()
        try:
            before = canonical(tx) if a.check else None
            rep = apply_plan(tx, plan)
            checks = verify(tx, plan)
            cnt = counts(tx)
            print_report(plan, rep, checks, cnt)
            ok = all(c[1] for c in checks)
            if a.check:
                after = canonical(tx)
                same = before == after
                print("running graph equals a fresh build:", same)
                if not same:
                    for k in ("nodes", "rels"):
                        gone, new = sorted(set(before[k]) - set(after[k])), sorted(set(after[k]) - set(before[k]))
                        print(f"  {k}: {len(gone)} only in the running graph, {len(new)} only in the build")
                tx.rollback()
                return 0 if (ok and same) else 1
            if a.apply and ok:
                tx.commit()
                print("COMMITTED")
                is_live = uri.rstrip("/").endswith(":7687") and os.environ.get("NF1_BUILD_LIVE") == "1"
                if is_live and a.close_issues and not a.no_close_issues:
                    _autoclose_graphed_issues(set(plan["publications"]))
                return 0
            tx.rollback()
            print("ROLLED BACK" + ("" if ok else " (a check failed)"))
            return 0 if ok else 1
        except Exception:
            tx.rollback()
            raise


def _autoclose_graphed_issues(built_pmids):
    """Best-effort auto-close of open [DIRK] issues after a live graph commit."""
    p = ROOT / "scripts" / "close_graphed_issues.py"
    spec = importlib.util.spec_from_file_location("close_graphed_issues", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        res = mod.close_graphed_issues(root=ROOT, built_pmids=built_pmids, apply=True)
        print(
            f"auto-closed [DIRK] issues: {res['closed_count']}/{res['eligible']} eligible"
            + (f" ({len(res['errors'])} errors)" if res["errors"] else "")
        )
    except Exception as exc:
        print(f"WARNING: graph committed, but auto-closing [DIRK] issues failed: {exc}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
