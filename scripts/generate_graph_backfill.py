#!/usr/bin/env python3
"""Generate the claim-state backfill migration from claims/accepted/*.json.

Static Cypher (one block per accepted claim) is what bootstrap.py replays, so the claim JSON
stays the source of truth and this script is how a migration is reproduced when a field is
added. Run:  uv run python scripts/generate_graph_backfill.py [output.cypher]

Per accepted claim it writes: the flattened semantic_triple and result_polarity on the Claim
node; HAS_SUBJECT / HAS_OBJECT matching the CURRENT triple (stale ones removed); removal of the
claim from every direct edge that is not its current (subject, predicate, object, polarity);
and the polarity-keyed coalesced direct edge with biolink_predicate and qualifiers from
edge_constraints.yaml predicate_mapping. Only claims in claims/accepted/ are touched.
"""
import glob
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "scientific-governance" / "scientific-claim-rules" / "edge_constraints.yaml"
DEFAULT_OUT = ROOT / "knowledge_graph" / "migrations" / "009_claim_state_polarity_biolink.cypher"
QUALIFIERS = ("qualified_predicate", "object_aspect_qualifier", "object_direction_qualifier")
# Predicates whose Biolink mapping changed in spec v2.1 (issue 92): refresh ALL edges of these types.
CHANGED_V21 = ("ENCODES", "TARGETS", "ACTIVATES", "INHIBITS")

# CURIE -> graph key. Node keys follow node_schemas.yaml unique_on (Gene symbol, Disease/Protein/Drug name,
# Phenotype hpo_id). Names/symbols were resolved earlier through OLS4 and HGNC, and exist in the graph.
GENE = {"NCBIGene:4763": "NF1", "NCBIGene:2124": "EVI2B", "NCBIGene:2123": "EVI2A", "NCBIGene:4974": "OMG",
        "NCBIGene:161742": "SPRED1", "NCBIGene:3265": "HRAS", "NCBIGene:5921": "RASA1"}
DISEASE = {"MONDO:0018975": "Neurofibromatosis type 1", "MONDO:0003304": "Plexiform neurofibroma",
           "MONDO:0016167": "Optic pathway glioma", "MONDO:0016755": "Neurofibroma", "MONDO:0012669": "Legius syndrome"}
PHENO = {"HP:0000957", "HP:0001480", "HP:0009737", "HP:0001324", "HP:0000006", "HP:0001442", "HP:0007565", "HP:0000997"}
DRUG = {"CHEBI:90227": "Selumetinib"}
PROT = {"UniProtKB:P21359": "Neurofibromin"}
YEAST = {"NCBIGene:852437", "NCBIGene:854073", "NCBIGene:855625"}  # no hgnc_id, so no Gene node (issue 28)


def q(s):
    # no semicolons in strings or comments: bootstrap.py splits on them
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'").replace(";", ",").replace("\n", " ") + "'"


def node(label, curie):
    """(label, key, value) of the graph node for an entity, or None if it has no node."""
    if curie in YEAST:
        return None
    if label == "Gene":
        return label, "symbol", GENE[curie]
    if label == "Disease":
        return label, "name", DISEASE[curie]
    if label == "Protein":
        return label, "name", PROT[curie]
    if label == "Drug":
        return label, "name", DRUG[curie]
    if label == "Phenotype":
        assert curie in PHENO, curie
        return label, "hpo_id", curie
    return None  # Mutation etc: identifier is a gene CURIE, not an hgvs_cdna


def pat(n, var):
    return f"({var}:{n[0]} {{{n[1]}: {q(n[2])}}})"


def test(n, var):
    return f"({var}:{n[0]} AND {var}.{n[1]} = {q(n[2])})"


def mapping(spec, predicate):
    entry = spec["predicate_mapping"].get(predicate)
    if isinstance(entry, str):
        return entry, {k: None for k in QUALIFIERS}
    if isinstance(entry, dict):
        return entry["biolink_predicate"], {k: entry.get(k) for k in QUALIFIERS}
    raise SystemExit(f"{predicate} has no predicate_mapping entry")


def cypher_map(m):
    return "{" + ", ".join(f"{k}: {'null' if v is None else q(v)}" for k, v in m.items()) + "}"


def main(out):
    spec = yaml.safe_load(SPEC.read_text())
    edge_types = spec["edge_types"]
    stmts, report = [], []
    types = ", ".join(q(t) for t in CHANGED_V21)

    # 1. every coalesced edge, and every edge of a changed-mapping type, gets the default polarity
    stmts.append(
        f"MATCH ()-[r]->()\nWHERE (r.claim_ids IS NOT NULL OR type(r) IN [{types}]) AND r.result_polarity IS NULL\n"
        "SET r.result_polarity = 'positive'")

    for f in sorted(glob.glob(str(ROOT / "claims" / "accepted" / "*.json"))):
        c = json.load(open(f))
        if c["status"] != "accepted":
            raise SystemExit(f"{c['claim_id']} is in claims/accepted/ but status is {c['status']}")
        cid, t = c["claim_id"], c["semantic_triple"]
        pol = t.get("result_polarity", "positive")
        pred = t["predicate"]
        labels = {}
        for r in c["related_nodes"]:
            labels.setdefault(r["identifier"], r["label"])
        sl, ol = labels.get(t["subject_id"]), labels.get(t["object_id"])
        sn = node(sl, t["subject_id"])
        on = node(ol, t["object_id"])
        e = edge_types.get(pred)
        legal = bool(e) and sl in e["from"] and ol in e["to"] and sn and on
        report.append((cid, pred, pol, "direct edge" if legal else "no direct edge"))

        stmts.append(
            f"MATCH (c:Claim {{claim_id: {q(cid)}, status: 'accepted'}})\n"
            f"SET c.subject = {q(t['subject'])}, c.subject_id = {q(t['subject_id'])},\n"
            f"    c.predicate = {q(pred)}, c.object = {q(t['object'])}, c.object_id = {q(t['object_id'])},\n"
            f"    c.result_polarity = {q(pol)}")
        # Layer 2: HAS_SUBJECT / HAS_OBJECT must match the current triple, so drop stale ones first
        for rel, n, var in (("HAS_SUBJECT", sn, "s"), ("HAS_OBJECT", on, "o")):
            cond = f"WHERE NOT {test(n, 'n')}\n" if n else ""
            stmts.append(f"MATCH (c:Claim {{claim_id: {q(cid)}, status: 'accepted'}})-[h:{rel}]->(n)\n{cond}DELETE h")
            if n:
                stmts.append(f"MATCH (c:Claim {{claim_id: {q(cid)}, status: 'accepted'}}), {pat(n, var)}\nMERGE (c)-[:{rel}]->({var})")
        # Layer 1: leave every direct edge that is not this claim's current edge
        keep_edge = (f"({test(sn, 'a')} AND {test(on, 'b')} AND type(old) = {q(pred)} "
                     f"AND coalesce(old.result_polarity, 'positive') = {q(pol)})") if legal else "false"
        stmts.append(
            f"MATCH (c:Claim {{claim_id: {q(cid)}, status: 'accepted'}})\n"
            f"MATCH (a)-[old]->(b)\nWHERE c.claim_id IN coalesce(old.claim_ids, []) AND NOT {keep_edge}\n"
            "SET old.claim_ids = [x IN old.claim_ids WHERE x <> c.claim_id]\nWITH old\nSET old.n_claims = size(old.claim_ids)")
        if legal:
            bio, qual = mapping(spec, pred)
            stmts.append(
                f"MATCH (c:Claim {{claim_id: {q(cid)}, status: 'accepted'}}), {pat(sn, 's')}, {pat(on, 'o')}\n"
                f"MERGE (s)-[r:{pred} {{result_polarity: {q(pol)}}}]->(o)\n"
                f"SET r.biolink_predicate = {q(bio)},\n"
                "    r.claim_ids = CASE WHEN c.claim_id IN coalesce(r.claim_ids, []) THEN r.claim_ids ELSE coalesce(r.claim_ids, []) + c.claim_id END\n"
                f"WITH r\nSET r.n_claims = size(r.claim_ids)\nSET r += {cypher_map(qual)}")

    # 3. Biolink fields on every edge of a type whose mapping changed in v2.1, including seed edges
    for pred in CHANGED_V21:
        bio, qual = mapping(spec, pred)
        stmts.append(f"MATCH ()-[r:{pred}]->()\nSET r.biolink_predicate = {q(bio)}\nSET r += {cypher_map(qual)}")

    hdr = (
        "// Migration 009: bring the live graph in line with edge_constraints.yaml v2.1 (issues 92 and 93).\n"
        "// GENERATED by scripts/generate_graph_backfill.py from claims/accepted/ - do not hand edit, regenerate.\n"
        "// Idempotent. Touches only Claim nodes whose claim_id is in claims/accepted/ and whose status is accepted.\n"
        "// (1) result_polarity positive on every coalesced edge and on every edge of ENCODES, TARGETS, ACTIVATES, INHIBITS.\n"
        "// (2) per claim: current semantic_triple and result_polarity on the Claim node, stale HAS_SUBJECT and HAS_OBJECT\n"
        "//     removed, the claim removed from any direct edge that is not its current one (retired ASSOCIATED_WITH edges\n"
        "//     are kept with n_claims 0 because they may be seed edges), and the polarity-keyed coalesced edge written\n"
        "//     with biolink_predicate and qualifiers. Triples illegal under edge_constraints.yaml get no direct edge.\n"
        "// (3) biolink_predicate and qualifiers refreshed on all edges of the four types whose mapping changed.\n"
        "// ABOUT edges are left alone. No source_tier or cited_pmids fields are written.\n\n")
    Path(out).write_text(hdr + ";\n\n".join(stmts) + ";\n")
    print(f"wrote {out}: {len(stmts)} statements for {len(report)} accepted claims")
    print("direct edge:", sum(1 for r in report if r[3] == "direct edge"), "| no direct edge:",
          [r[0] for r in report if r[3] != "direct edge"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT)
