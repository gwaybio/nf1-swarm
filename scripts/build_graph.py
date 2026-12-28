#!/usr/bin/env python3
"""Deterministic, backend-agnostic knowledge graph build plan (DESIGN.md G1, G9).

Reads `knowledge-graph/seeds/0*.cypher`, `knowledge-graph/seeds/entity_names.csv`,
`claims/accepted/*.json`, and `assertions/accepted/<verdict>/A*.json` into a single deterministic
`plan` dictionary consumed by `scripts/build_ladybug.py`, `scripts/update_stats.py`,
`scripts/refresh_entity_names.py`, and `scripts/close_graphed_issues.py`.

What the plan defines (DESIGN.md B5):
  * the seed files (`knowledge-graph/seeds/0*.cypher`, entities keyed by CURIE in `id`, G3a);
  * an entity node for every identifier in a claim's `related_nodes`, merged on `id` (so a seed node is reused). Its name
    (`symbol` for a `Gene`) comes from the seed node, else `knowledge-graph/seeds/entity_names.csv`, else the node is created
    with its `id` only. A missing name never blocks a claim;
  * a `Publication` per source paper, keyed by the bare PMID and DOI;
  * a `Claim` node per accepted claim carrying exactly the properties `node_schemas.yaml` lists for `Claim` (copied from the
    file), `reinforced_by` and `contradicted_by` (PMID lists from `literature_history`), `EXTRACTED_FROM` to its `Publication`,
    and a `HAS_SUBJECT` or `HAS_OBJECT` link to every entity in `related_nodes`, of the type the file gives (G2c);
  * for a claim WITH a triple, one summary edge typed by the predicate between subject and object, merged on subject,
    predicate, object and `result_polarity`, carrying `claim_ids` and `first_reported` (the earliest `source_date` among its
    claims). A claim WITHOUT a triple has no edge (G4). Every edge of a type in `edge_constraints.yaml`, seed edges
    included, gets that type's `biolink_predicate` and qualifier slots, and every edge between entities that lacks a
    `result_polarity` gets `'positive'` (the default). The seed `approval_date` edges stay as they are.
  * no `ABOUT` edge, no `graph_representation`, no flattened triple on the `Claim` node, no versioning.

To build and verify the LadybugDB knowledge graph, run:
    uv run python scripts/build_ladybug.py --fts
"""
from __future__ import annotations

import csv
import importlib.util
import json
import re
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SPECS = ROOT / "scientific-governance" / "scientific-claim-rules"
LINK_TYPES = ("HAS_SUBJECT", "HAS_OBJECT")
COMPUTED = ("reinforced_by", "contradicted_by")        # taken from literature_history, not copied
STALE_NODE_PROPS = ("extracted_by", "extraction_date", "curation_date", "curated_by", "graph_representation")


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


# ---------------------------------------------------------------------------------------------------- helpers
def name_key(label):
    return "symbol" if label == "Gene" else "name"
