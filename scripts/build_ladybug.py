#!/usr/bin/env python3
"""Build an embedded LadybugDB (.lbug) knowledge graph alongside Neo4j (issue #893; DESIGN.md G1, G9).

WHY:
  Neo4j remains the live graph backend, but requires a running JVM/Docker daemon and takes ~2 minutes
  to rebuild. LadybugDB is an MIT-licensed, zero-dependency embedded columnar graph database that builds
  the full NF1 knowledge graph from the exact same canonical sources (claims/accepted/*.json +
  knowledge-graph/seeds/0*.cypher) into a portable single-file .lbug database in ~4-5 seconds, enabling
  fast zero-Docker CI checks, easy local researcher distribution, and optional native BM25 full-text search.

WHAT:
  * Reuses load_inputs() and make_plan() directly from scripts/build_graph.py (single source of truth).
  * Uses Option A schema: per-label node tables from node_schemas.yaml (Gene, Protein, Pathway, Mutation,
    Phenotype, Disease, Drug, ClinicalTrial, CellLine, AnimalModel, Dataset, Publication, Claim, Counter)
    plus REL TABLE / REL TABLE GROUP definitions from edge_constraints.yaml (and seed ASSOCIATED_WITH),
    preserving Neo4j Cypher label compatibility for knowledge-graph/queries/.
  * Executes knowledge-graph/seeds/0*.cypher (adapting Neo4j's `REMOVE x.prop` to `SET x.prop = NULL`),
    bulk-loads entities, publications, claims, and HAS_SUBJECT/HAS_OBJECT/EXTRACTED_FROM links via COPY FROM,
    coalesces summary edges with Biolink predicates and qualifiers, and runs CHECKPOINT.
  * Runs all 14 verification checks matching scripts/build_graph.py:verify().
  * Builds inside a temporary directory next to --output and atomically swaps into place via os.replace()
    ONLY when every check passes.

WHAT IT DELIBERATELY DOES NOT DO:
  * Does not connect to or modify Neo4j.
  * Does not modify any claim JSON files, seed files, or governance specs.
  * Does not close GitHub issues.
  * Does not overwrite --output if any build step or verification check fails (or under --check).

USAGE:
  uv run --extra ladybug python scripts/build_ladybug.py
  uv run --extra ladybug python scripts/build_ladybug.py --output /tmp/nf1.lbug --fts
  uv run --extra ladybug python scripts/build_ladybug.py --output /tmp/nf1.lbug --check
  uv run --extra ladybug python scripts/build_ladybug.py --output /tmp/nf1.lbug --no-validate
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "knowledge-graph" / "nf1_kg.lbug"

INT_PROPS = frozenset({
    "molecular_weight_kda",
    "enrollment",
    "year_start",
    "year",
    "evidence_strength",
    "source_year",
    "value",
})
LIST_PROPS = frozenset({"reinforced_by", "contradicted_by", "claim_ids"})

# Seed file 02_disease_phenotypes.cypher still emits retired ASSOCIATED_WITH edges;
# LadybugDB's strict DDL requires declaring them so seed Cypher executes verbatim.
SEED_ONLY_EDGES = {
    "ASSOCIATED_WITH": [
        ("Gene", "Disease"),
        ("Disease", "Phenotype"),
    ],
}

BIO_EDGE_PROPS_DDL = (
    "result_polarity STRING, biolink_predicate STRING, "
    "qualified_predicate STRING, object_aspect_qualifier STRING, object_direction_qualifier STRING, "
    "claim_ids STRING[], first_reported STRING, source STRING, approval_date STRING"
)
BIO_EDGE_PROP_NAMES = (
    "result_polarity",
    "biolink_predicate",
    "qualified_predicate",
    "object_aspect_qualifier",
    "object_direction_qualifier",
    "claim_ids",
    "first_reported",
    "source",
    "approval_date",
)
REMOVE_PROP_RE = re.compile(r"\bREMOVE\s+([A-Za-z_]\w*\.[A-Za-z_]\w*)\b")


def _load_build_graph():
    """Import scripts/build_graph.py without relying on sys.path."""
    p = Path(__file__).resolve().parent / "build_graph.py"
    spec = importlib.util.spec_from_file_location("nf1_build_graph", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_assertion_graph():
    """Import scripts/assertion_graph.py without relying on sys.path."""
    p = Path(__file__).resolve().parent / "assertion_graph.py"
    spec = importlib.util.spec_from_file_location("nf1_assertion_graph", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _require_ladybug():
    try:
        import ladybug as lb
    except ImportError as exc:
        raise SystemExit(
            "ladybug is not installed. Run with the optional extra:\n"
            "  uv run --extra ladybug python scripts/build_ladybug.py"
        ) from exc
    return lb


def _col_type(prop: str) -> str:
    if prop in INT_PROPS:
        return "INT64"
    if prop in LIST_PROPS:
        return "STRING[]"
    return "STRING"


def _fmt_csv_val(prop: str, val) -> str:
    if val is None:
        return ""
    if prop in LIST_PROPS:
        return "[" + ",".join(str(x) for x in val) + "]"
    return str(val)


def _single(conn, query: str, params: dict | None = None):
    res = conn.execute(query, params or {})
    return res.get_next()[0]


def _rows(conn, query: str, params: dict | None = None) -> list[dict]:
    res = conn.execute(query, params or {})
    cols = res.get_column_names()
    return [dict(zip(cols, row)) for row in res.get_all()]


def schema_layout(plan: dict, inp: dict) -> dict:
    """Derive Option A node tables, column lists, and relationship tables from YAML specs."""
    ns = inp["node_schemas"]
    et = inp["edge_types"]
    entity_labels = sorted(plan["entity_labels"])

    node_cols: dict[str, list[str]] = {"Counter": ["name", "value"]}
    node_pks: dict[str, str] = {"Counter": "name"}
    for label, spec in ns.items():
        if label == "Publication":
            cols = ["pmid", "doi", "title", "year", "journal", "first_author"]
            pk = "pmid"
        elif label == "Claim":
            cols = list(spec["required"]) + list(spec["optional"])
            pk = "claim_id"
        else:
            cols = list(spec["required"]) + list(spec["optional"])
            pk = "id"
        node_cols[label] = cols
        node_pks[label] = pk

    bio_preds = sorted(p for p, spec in et.items() if spec.get("biolink_predicate"))
    rel_tables = (
        bio_preds
        + sorted(SEED_ONLY_EDGES)
        + ["HAS_SUBJECT", "HAS_OBJECT", "EXTRACTED_FROM", "SUPPORTS", "CONTRADICTS", "VALIDATED_IN"]
    )
    return {
        "node_cols": node_cols,
        "node_pks": node_pks,
        "entity_labels": entity_labels,
        "bio_preds": bio_preds,
        "rel_tables": rel_tables,
    }


def create_schema(conn, plan: dict, inp: dict, layout: dict) -> None:
    """Create Option A per-label node tables and REL TABLE / REL TABLE GROUPs."""
    for label, cols in layout["node_cols"].items():
        pk = layout["node_pks"][label]
        col_defs = ", ".join(
            f"{c} {_col_type(c)}" + (" PRIMARY KEY" if c == pk else "")
            for c in cols
        )
        conn.execute(f"CREATE NODE TABLE {label}({col_defs})")

    et = inp["edge_types"]
    for pred in layout["bio_preds"]:
        spec = et[pred]
        pairs = [(f, t) for f in spec["from"] for t in spec["to"]]
        pair_ddl = ", ".join(f"FROM {f} TO {t}" for f, t in pairs)
        kind = "REL TABLE" if len(pairs) == 1 else "REL TABLE GROUP"
        conn.execute(f"CREATE {kind} {pred}({pair_ddl}, {BIO_EDGE_PROPS_DDL})")

    for pred, pairs in SEED_ONLY_EDGES.items():
        pair_ddl = ", ".join(f"FROM {f} TO {t}" for f, t in pairs)
        kind = "REL TABLE" if len(pairs) == 1 else "REL TABLE GROUP"
        conn.execute(f"CREATE {kind} {pred}({pair_ddl}, result_polarity STRING)")

    for lt in ("HAS_SUBJECT", "HAS_OBJECT"):
        pair_ddl = ", ".join(f"FROM Claim TO {lbl}" for lbl in layout["entity_labels"])
        conn.execute(f"CREATE REL TABLE GROUP {lt}({pair_ddl})")

    conn.execute("CREATE REL TABLE EXTRACTED_FROM(FROM Claim TO Publication)")
    conn.execute("CREATE REL TABLE SUPPORTS(FROM Claim TO Claim)")
    conn.execute("CREATE REL TABLE CONTRADICTS(FROM Claim TO Claim)")
    conn.execute("CREATE REL TABLE GROUP VALIDATED_IN(FROM Claim TO CellLine, FROM Claim TO AnimalModel)")


def apply_plan(conn, plan: dict, inp: dict, layout: dict, csv_dir: Path, bg) -> dict:
    """Populate an empty LadybugDB database from seeds + make_plan()."""
    rep = {"names": {"seed": 0, "table": 0, "id only": []}}
    node_cols = layout["node_cols"]
    entity_labels = layout["entity_labels"]
    bio_preds = layout["bio_preds"]

    # 1. Execute seed Cypher files (adapting REMOVE x.p -> SET x.p = NULL)
    for sf in plan["seed_files"]:
        for st in bg.split_statements(sf):
            st_adapted = REMOVE_PROP_RE.sub(r"SET \1 = NULL", st)
            conn.execute(st_adapted)

    # 2. Default result_polarity = 'positive' on entity-to-entity seed edges
    for pred in bio_preds + list(SEED_ONLY_EDGES):
        conn.execute(
            f"MATCH ()-[r:{pred}]->() WHERE r.result_polarity IS NULL SET r.result_polarity = 'positive'"
        )

    # 3. Raise Counter nodes to at least the folder floor
    for name, floor in plan["counters"].items():
        conn.execute("MERGE (c:Counter {name: $n}) ON CREATE SET c.value = 0", {"n": name})
        conn.execute(
            "MATCH (c:Counter {name: $n}) SET c.value = CASE WHEN c.value >= $v THEN c.value ELSE $v END",
            {"n": name, "v": floor},
        )

    # 4. Read existing seed entities to reuse them and detect label mismatches
    existing: dict[str, tuple[str, str | None]] = {}
    for lbl in entity_labels:
        nk = bg.name_key(lbl)
        if nk in node_cols[lbl]:
            q = f"MATCH (n:{lbl}) RETURN n.id AS id, n.{nk} AS nm"
        else:
            q = f"MATCH (n:{lbl}) RETURN n.id AS id, NULL AS nm"
        for row in _rows(conn, q):
            existing[row["id"]] = (lbl, row["nm"])

    new_by_label: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    for ident, label in plan["entities"].items():
        if ident in existing:
            if existing[ident][0] != label:
                raise bg.BuildError(f"{ident}: claims say {label}, the seeds hold {existing[ident][0]}")
            if existing[ident][1]:
                rep["names"]["seed"] += 1
                continue
            nm = plan["names"].get(ident)
            nk = bg.name_key(label)
            if nm and nk in node_cols[label]:
                conn.execute(f"MATCH (n:{label} {{id: $id}}) SET n.{nk} = $nm", {"id": ident, "nm": nm})
                rep["names"]["table"] += 1
            else:
                rep["names"]["id only"].append((ident, label))
            continue
        nm = plan["names"].get(ident)
        new_by_label[label].append((ident, nm))
        if nm:
            rep["names"]["table"] += 1
        else:
            rep["names"]["id only"].append((ident, label))

    # 5. Bulk load new entities per label via COPY FROM
    csv_dir.mkdir(parents=True, exist_ok=True)
    for label, rows in sorted(new_by_label.items()):
        if not rows:
            continue
        cols = node_cols[label]
        nk = bg.name_key(label)
        p = csv_dir / f"node_{label}.csv"
        with open(p, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(cols)
            for ident, nm in rows:
                rec = {"id": ident}
                if nm and nk in cols:
                    rec[nk] = nm
                w.writerow([_fmt_csv_val(c, rec.get(c)) for c in cols])
        conn.execute(f"COPY {label} FROM '{p}' (HEADER=true, PARALLEL=false, DELIM=',', QUOTE='\"', ESCAPE='\"', AUTO_DETECT=false)")

    # 6. Bulk load Publications
    if plan["publications"]:
        pub_cols = node_cols["Publication"]
        pub_csv = csv_dir / "node_Publication.csv"
        with open(pub_csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(pub_cols)
            for pub in plan["publications"].values():
                w.writerow([_fmt_csv_val(c, pub.get(c)) for c in pub_cols])
        conn.execute(f"COPY Publication FROM '{pub_csv}' (HEADER=true, PARALLEL=false, DELIM=',', QUOTE='\"', ESCAPE='\"', AUTO_DETECT=false)")

    # 7. Bulk load Claims + EXTRACTED_FROM + HAS_SUBJECT/HAS_OBJECT
    if plan["claims"]:
        claim_cols = node_cols["Claim"]
        claim_csv = csv_dir / "node_Claim.csv"
        with open(claim_csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(claim_cols)
            for c in plan["claims"]:
                props = c["props"]
                w.writerow([_fmt_csv_val(col, props.get(col)) for col in claim_cols])
        conn.execute(f"COPY Claim FROM '{claim_csv}' (HEADER=true, PARALLEL=false, DELIM=',', QUOTE='\"', ESCAPE='\"', AUTO_DETECT=false)")

        ef_csv = csv_dir / "rel_EXTRACTED_FROM.csv"
        with open(ef_csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["from", "to"])
            for c in plan["claims"]:
                w.writerow([c["claim_id"], c["pmid"]])
        conn.execute(f"COPY EXTRACTED_FROM FROM '{ef_csv}' (HEADER=true, PARALLEL=false, DELIM=',', QUOTE='\"', ESCAPE='\"', AUTO_DETECT=false)")

        links_grouped: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for c in plan["claims"]:
            cid = c["claim_id"]
            for lt, ident in c["links"]:
                lbl = plan["entities"][ident]
                links_grouped[(lt, lbl)].append((cid, ident))
        for (lt, lbl), pairs in sorted(links_grouped.items()):
            p = csv_dir / f"rel_{lt}_{lbl}.csv"
            with open(p, "w", newline="") as fh:
                w = csv.writer(fh, lineterminator="\n")
                w.writerow(["from", "to"])
                w.writerows(pairs)
            conn.execute(f"COPY {lt} FROM '{p}' (from='Claim', to='{lbl}', HEADER=true, PARALLEL=false, DELIM=',', QUOTE='\"', ESCAPE='\"', AUTO_DETECT=false)")

    # 8. Merge summary edges (coalesces onto seed edges sharing (subject, predicate, object, polarity))
    for e in plan["edges"]:
        pred, sl, ol = e["predicate"], e["slabel"], e["olabel"]
        conn.execute(
            f"MATCH (a:{sl} {{id: $s}}), (b:{ol} {{id: $o}}) "
            f"MERGE (a)-[r:{pred} {{result_polarity: $pol}}]->(b) "
            f"SET r.claim_ids = $ids, r.first_reported = $first",
            {
                "s": e["subject"],
                "o": e["object"],
                "pol": e["polarity"],
                "ids": e["claim_ids"],
                "first": e["first_reported"],
            },
        )

    # 9. Stamp biolink_predicate and qualifier_slots onto every biological edge (including seed edges)
    et = inp["edge_types"]
    for pred in bio_preds:
        spec = et[pred]
        qslots = spec.get("qualifier_slots") or {}
        sets = ["r.biolink_predicate = $bp"]
        params = {"bp": spec["biolink_predicate"]}
        for k, v in qslots.items():
            sets.append(f"r.{k} = ${k}")
            params[k] = v
        conn.execute(f"MATCH ()-[r:{pred}]->() SET " + ", ".join(sets), params)

    # 10. Load accepted Assertions (H6: Assertion nodes + CITES_CLAIM + SUPERSEDES edges)
    ag = _load_assertion_graph()
    assertion_plan = plan.get("assertion_plan")
    if assertion_plan is None:
        assertions = ag.load_accepted_assertions(Path(inp["root"]) / "assertions" / "accepted")
        assertion_plan = ag.make_assertion_plan(assertions)
    rep["assertions"] = ag.apply_assertion_plan_ladybug(conn, assertion_plan)

    return rep


def build_fts_index(conn) -> None:
    """Install/load the LadybugDB FTS extension and index Claim.claim_text."""
    try:
        conn.execute("LOAD fts")
    except Exception:
        conn.execute("INSTALL fts")
        conn.execute("LOAD fts")
    conn.execute("CALL CREATE_FTS_INDEX('Claim', 'claim_text_idx', ['claim_text'])")


def verify(conn, plan: dict, inp: dict, layout: dict, bg) -> list[tuple[str, bool, str]]:
    """Run all 14 verification checks matching scripts/build_graph.py:verify()."""
    res: list[tuple[str, bool, str]] = []
    add = lambda n, ok, d="": res.append((n, bool(ok), d))

    n_claims = len(plan["claims"])
    add(
        "Claim nodes equal accepted files",
        _single(conn, "MATCH (c:Claim) RETURN count(c)") == n_claims,
        f"{n_claims}",
    )

    claim_cols = layout["node_cols"]["Claim"]
    ret = ", ".join(f"c.{col} AS {col}" for col in claim_cols)
    got_claims = {
        row["claim_id"]: {k: v for k, v in row.items() if v is not None}
        for row in _rows(conn, f"MATCH (c:Claim) RETURN {ret}")
    }
    bad = sum(got_claims.get(c["claim_id"]) != c["props"] for c in plan["claims"])
    add(
        "every Claim node holds exactly the schema properties of its file",
        bad == 0,
        f"{bad} differ",
    )

    n_links = sum(len(c["links"]) for c in plan["claims"])
    add(
        "HAS_SUBJECT + HAS_OBJECT links equal related_nodes entries",
        _single(conn, "MATCH (:Claim)-[r:HAS_SUBJECT|HAS_OBJECT]->() RETURN count(r)") == n_links,
        f"{n_links}",
    )
    add(
        "one EXTRACTED_FROM per claim",
        _single(conn, "MATCH (:Claim)-[r:EXTRACTED_FROM]->(:Publication) RETURN count(r)") == n_claims,
    )
    add(
        "Publication nodes equal source papers",
        _single(conn, "MATCH (p:Publication) RETURN count(p)") == len(plan["publications"]),
        f"{len(plan['publications'])}",
    )

    tables = _rows(conn, "CALL show_tables() RETURN name, type")
    rel_table_names = {t["name"] for t in tables if t["type"] == "REL"}
    add("no ABOUT edge", "ABOUT" not in rel_table_names)

    stale = set(bg.STALE_NODE_PROPS) | {"subject", "subject_id", "object", "object_id", "predicate"}
    stale_found = []
    for tbl in tables:
        if tbl["type"] == "NODE" and tbl["name"] in layout["node_cols"]:
            for col in _rows(conn, f"CALL table_info('{tbl['name']}') RETURN name"):
                if col["name"] in stale:
                    stale_found.append((tbl["name"], col["name"]))
    add("no stale property on any node", len(stale_found) == 0, str(stale_found))

    claims_by_edge: dict[tuple[str, str, str, str], tuple[list[str], str]] = {}
    for pred in layout["bio_preds"]:
        for r in _rows(
            conn,
            f"MATCH (a)-[e:{pred}]->(b) WHERE e.claim_ids IS NOT NULL "
            f"RETURN a.id AS s, e.result_polarity AS p, b.id AS o, e.claim_ids AS ids, e.first_reported AS fr",
        ):
            claims_by_edge[(r["s"], pred, r["o"], r["p"])] = (r["ids"], r["fr"])
    want = {
        (e["subject"], e["predicate"], e["object"], e["polarity"]): (e["claim_ids"], e["first_reported"])
        for e in plan["edges"]
    }
    add(
        "summary edges carry exactly the claims that produce them",
        claims_by_edge == want,
        f"{len(claims_by_edge)}/{len(want)} edges",
    )

    with_triple = {c["claim_id"] for c in plan["claims"] if c["triple"]}
    listed = {cid for ids, _ in claims_by_edge.values() for cid in ids}
    add("a claim with no triple is on no edge", listed == with_triple)

    id_counts: dict[str, int] = defaultdict(int)
    for lbl in layout["entity_labels"]:
        for r in _rows(conn, f"MATCH (n:{lbl}) RETURN n.id AS id"):
            id_counts[r["id"]] += 1
    dups = sum(1 for v in id_counts.values() if v > 1)
    add("no duplicate entity id", dups == 0, f"{dups} dups")

    dup_edges = 0
    for pred in layout["bio_preds"] + list(SEED_ONLY_EDGES):
        dup_edges += _single(
            conn,
            f"MATCH (a)-[e:{pred}]->(b) "
            f"WITH a.id AS s, b.id AS o, e.result_polarity AS p, count(*) AS k "
            f"WHERE k > 1 RETURN count(*)",
        )
    add("no duplicate edge on (subject, type, object, polarity)", dup_edges == 0, f"{dup_edges} dups")

    null_pol = 0
    for pred in layout["bio_preds"] + list(SEED_ONLY_EDGES):
        null_pol += _single(conn, f"MATCH ()-[r:{pred}]->() WHERE r.result_polarity IS NULL RETURN count(r)")
    add("every edge between entities has a result_polarity", null_pol == 0, f"{null_pol} null")

    null_ids = sum(
        _single(conn, f"MATCH (n:{lbl}) WHERE n.id IS NULL RETURN count(n)")
        for lbl in layout["entity_labels"]
    )
    add("every entity node has an id", null_ids == 0, f"{null_ids} null")

    ctr = {r["n"]: r["v"] for r in _rows(conn, "MATCH (c:Counter) RETURN c.name AS n, c.value AS v")}
    add(
        "counters at or above the highest id in the claim folders",
        all(ctr.get(k, -1) >= v for k, v in plan["counters"].items()),
        str(ctr),
    )
    return res


def canonical(conn, layout: dict) -> dict[str, list[str]]:
    """Whole graph as sorted JSON strings (nodes, then relationships), ignoring internal FTS tables."""
    j = lambda x: json.dumps(x, sort_keys=True, default=str)
    nodes: list[str] = []
    for label, cols in sorted(layout["node_cols"].items()):
        ret = ", ".join(f"n.{c} AS {c}" for c in cols)
        for row in _rows(conn, f"MATCH (n:{label}) RETURN {ret}"):
            props = {k: v for k, v in row.items() if v is not None}
            nodes.append(j([[label], props]))

    rels: list[str] = []
    node_pk = layout["node_pks"]

    def _endpoint_key(lbl: str) -> str:
        return node_pk[lbl]

    # Entity-to-entity edges
    for pred in layout["bio_preds"]:
        ret_ep = ", ".join(f"e.{p} AS ep_{p}" for p in BIO_EDGE_PROP_NAMES)
        for r in _rows(conn, f"MATCH (a)-[e:{pred}]->(b) RETURN label(a) AS al, a.id AS aid, label(b) AS bl, b.id AS bid, {ret_ep}"):
            ep = {p: r[f"ep_{p}"] for p in BIO_EDGE_PROP_NAMES if r[f"ep_{p}"] is not None}
            rels.append(j([r["al"], r["aid"], pred, ep, r["bl"], r["bid"]]))

    for pred in sorted(SEED_ONLY_EDGES):
        for r in _rows(conn, f"MATCH (a)-[e:{pred}]->(b) RETURN label(a) AS al, a.id AS aid, label(b) AS bl, b.id AS bid, e.result_polarity AS pol"):
            ep = {"result_polarity": r["pol"]} if r["pol"] is not None else {}
            rels.append(j([r["al"], r["aid"], pred, ep, r["bl"], r["bid"]]))

    # Layer 2 claim edges
    for lt in ("HAS_SUBJECT", "HAS_OBJECT"):
        for r in _rows(conn, f"MATCH (c:Claim)-[:{lt}]->(e) RETURN c.claim_id AS cid, label(e) AS el, e.id AS eid"):
            rels.append(j(["Claim", r["cid"], lt, {}, r["el"], r["eid"]]))

    for r in _rows(conn, "MATCH (c:Claim)-[:EXTRACTED_FROM]->(p:Publication) RETURN c.claim_id AS cid, p.pmid AS pmid"):
        rels.append(j(["Claim", r["cid"], "EXTRACTED_FROM", {}, "Publication", r["pmid"]]))

    for lt in ("SUPPORTS", "CONTRADICTS"):
        for r in _rows(conn, f"MATCH (a:Claim)-[:{lt}]->(b:Claim) RETURN a.claim_id AS aid, b.claim_id AS bid"):
            rels.append(j(["Claim", r["aid"], lt, {}, "Claim", r["bid"]]))

    for r in _rows(conn, "MATCH (c:Claim)-[:VALIDATED_IN]->(e) RETURN c.claim_id AS cid, label(e) AS el, e.id AS eid"):
        rels.append(j(["Claim", r["cid"], "VALIDATED_IN", {}, r["el"], r["eid"]]))

    # Layer 3 Assertion nodes & edges (when present)
    tables = _rows(conn, "CALL show_tables() RETURN name, type")
    existing_node_tables = {t["name"] for t in tables if t["type"] == "NODE"}
    existing_rel_tables = {t["name"] for t in tables if t["type"] == "REL"}
    if "Assertion" in existing_node_tables:
        a_cols = ("id", "question", "statement", "scope", "verdict", "independent_study_count", "status", "corpus_commit")
        ret = ", ".join(f"a.{c} AS {c}" for c in a_cols)
        for row in _rows(conn, f"MATCH (a:Assertion) RETURN {ret}"):
            props = {k: v for k, v in row.items() if v is not None}
            nodes.append(j([["Assertion"], props]))
    if "CITES_CLAIM" in existing_rel_tables:
        for r in _rows(
            conn,
            "MATCH (a:Assertion)-[e:CITES_CLAIM]->(c:Claim) "
            "RETURN a.id AS aid, e.role AS role, e.contribution AS contribution, c.claim_id AS cid",
        ):
            ep = {"role": r["role"], "contribution": r["contribution"]}
            rels.append(j(["Assertion", r["aid"], "CITES_CLAIM", ep, "Claim", r["cid"]]))
    if "SUPERSEDES" in existing_rel_tables:
        for r in _rows(conn, "MATCH (a:Assertion)-[:SUPERSEDES]->(b:Assertion) RETURN a.id AS aid, b.id AS bid"):
            rels.append(j(["Assertion", r["aid"], "SUPERSEDES", {}, "Assertion", r["bid"]]))

    return {"nodes": sorted(nodes), "rels": sorted(rels)}


def counts(conn, layout: dict) -> dict:
    tables = _rows(conn, "CALL show_tables() RETURN name, type")
    existing_node_tables = {t["name"] for t in tables if t["type"] == "NODE"}
    existing_rel_tables = {t["name"] for t in tables if t["type"] == "REL"}

    by_label = {}
    total_nodes = 0
    node_labels = sorted(set(layout["node_cols"]) | ({"Assertion"} & existing_node_tables))
    for lbl in node_labels:
        n = _single(conn, f"MATCH (n:{lbl}) RETURN count(n)")
        if n:
            by_label[lbl] = n
            total_nodes += n
    by_rel = {}
    total_edges = 0
    rel_names = sorted(set(layout["rel_tables"]) | ({"CITES_CLAIM", "SUPERSEDES"} & existing_rel_tables))
    for pred in rel_names:
        n = _single(conn, f"MATCH ()-[r:{pred}]->() RETURN count(r)")
        if n:
            by_rel[pred] = n
            total_edges += n
    return {
        "nodes by label": by_label,
        "relationships by type": by_rel,
        "total": {"nodes": total_nodes, "edges": total_edges},
    }


def build_database(
    output: Path,
    *,
    root: Path = ROOT,
    validate: bool = True,
    fts: bool = False,
) -> dict:
    """Build a fresh .lbug database atomically and return build metadata and check results."""
    lb = _require_ladybug()
    bg = _load_build_graph()
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    inp = bg.load_inputs(root=root, validate=validate)
    plan = bg.make_plan(inp)
    layout = schema_layout(plan, inp)
    t_plan = time.perf_counter()

    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".nf1_lbug_build_") as tmpdir:
        tmp_path = Path(tmpdir)
        tmp_db = tmp_path / "graph.lbug"
        db = lb.Database(str(tmp_db))
        conn = lb.Connection(db)
        try:
            create_schema(conn, plan, inp, layout)
            rep = apply_plan(conn, plan, inp, layout, tmp_path / "csv", bg)
            t_load = time.perf_counter()
            if fts:
                build_fts_index(conn)
            t_fts = time.perf_counter()
            checks = verify(conn, plan, inp, layout, bg)
            cnt = counts(conn, layout)
            t_verify = time.perf_counter()
            ok = all(c[1] for c in checks)
            if ok:
                conn.execute("CHECKPOINT")
        finally:
            conn.close()
            db.close()

        if ok:
            # Remove any stale WAL file alongside an older output DB before swapping
            wal = output.parent / (output.name + ".wal")
            if wal.exists():
                wal.unlink()
            os.replace(tmp_db, output)

    size_bytes = output.stat().st_size if ok and output.exists() else 0
    return {
        "ok": ok,
        "output": output,
        "plan": plan,
        "rep": rep,
        "checks": checks,
        "counts": cnt,
        "size_bytes": size_bytes,
        "timings": {
            "plan_s": t_plan - t0,
            "build_s": t_load - t_plan,
            "fts_s": t_fts - t_load,
            "verify_s": t_verify - t_fts,
            "total_s": t_verify - t0,
        },
    }


def check_database(
    target: Path,
    *,
    root: Path = ROOT,
    validate: bool = True,
) -> dict:
    """Verify that an existing .lbug database passes all 14 checks and matches a fresh build."""
    lb = _require_ladybug()
    bg = _load_build_graph()
    target = Path(target).resolve()
    if not target.exists():
        raise FileNotFoundError(f"LadybugDB file does not exist: {target}")

    t0 = time.perf_counter()
    inp = bg.load_inputs(root=root, validate=validate)
    plan = bg.make_plan(inp)
    layout = schema_layout(plan, inp)

    existing_db = lb.Database(str(target), read_only=True)
    existing_conn = lb.Connection(existing_db)
    try:
        checks = verify(existing_conn, plan, inp, layout, bg)
        before = canonical(existing_conn, layout)
    finally:
        existing_conn.close()
        existing_db.close()

    with tempfile.TemporaryDirectory(prefix="nf1_lbug_check_") as tmpdir:
        tmp_path = Path(tmpdir)
        tmp_db = tmp_path / "fresh.lbug"
        fresh_db = lb.Database(str(tmp_db))
        fresh_conn = lb.Connection(fresh_db)
        try:
            create_schema(fresh_conn, plan, inp, layout)
            apply_plan(fresh_conn, plan, inp, layout, tmp_path / "csv", bg)
            after = canonical(fresh_conn, layout)
        finally:
            fresh_conn.close()
            fresh_db.close()

    same = before == after
    diff = {}
    if not same:
        for k in ("nodes", "rels"):
            diff[k] = {
                "only_in_existing": len(set(before[k]) - set(after[k])),
                "only_in_fresh": len(set(after[k]) - set(before[k])),
            }
    ok = all(c[1] for c in checks) and same
    return {
        "ok": ok,
        "same": same,
        "checks": checks,
        "diff": diff,
        "elapsed_s": time.perf_counter() - t0,
    }


def print_build_report(res: dict) -> None:
    plan, rep, checks, cnt = res["plan"], res["rep"], res["checks"], res["counts"]
    tm = res["timings"]
    print(f"built {res['output']} from {len(plan['claims'])} accepted claim files and {len(plan['seed_files'])} seed files")
    print(
        "entity names: from the seeds", rep["names"]["seed"],
        "| from entity_names.csv", rep["names"]["table"],
        "| id only", len(rep["names"]["id only"]),
    )
    for label, n in sorted(Counter(l for _, l in rep["names"]["id only"]).items()):
        print(f"  id only, {label}: {n}")
    for k, v in cnt.items():
        print(f"{k}: {v}")
    print(
        f"timings: plan={tm['plan_s']:.2f}s build={tm['build_s']:.2f}s "
        f"fts={tm['fts_s']:.2f}s verify={tm['verify_s']:.2f}s total={tm['total_s']:.2f}s "
        f"| size={res['size_bytes'] / (1024 * 1024):.2f} MB"
    )
    for name, ok, detail in checks:
        print(f"  {'OK  ' if ok else 'FAIL'} {name}" + (f" ({detail})" if detail and not ok else ""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output .lbug file path (default: {DEFAULT_OUTPUT})",
    )
    ap.add_argument(
        "--fts",
        action="store_true",
        help="Build BM25 full-text search index (claim_text_idx) on Claim.claim_text",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="Verify that existing --output matches a fresh build and passes all 14 checks (read-only)",
    )
    ap.add_argument(
        "--no-validate",
        action="store_true",
        help="Skip claim_validator.py validation (faster when validator already ran)",
    )
    ap.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="Repository root containing claims/ and knowledge-graph/ (default: repo root)",
    )
    a = ap.parse_args(argv)

    bg = _load_build_graph()
    try:
        if a.check:
            res = check_database(a.output, root=a.root, validate=not a.no_validate)
            for name, ok, detail in res["checks"]:
                print(f"  {'OK  ' if ok else 'FAIL'} {name}" + (f" ({detail})" if detail and not ok else ""))
            print(f"existing .lbug equals a fresh build: {res['same']} ({res['elapsed_s']:.2f}s)")
            if not res["same"]:
                for k, d in res["diff"].items():
                    print(f"  {k}: {d['only_in_existing']} only in existing, {d['only_in_fresh']} only in fresh build")
            return 0 if res["ok"] else 1

        res = build_database(a.output, root=a.root, validate=not a.no_validate, fts=a.fts)
        print_build_report(res)
        return 0 if res["ok"] else 1
    except (bg.BuildError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
