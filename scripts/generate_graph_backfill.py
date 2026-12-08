#!/usr/bin/env python3
"""Generate the claim-state backfill migration from claims/accepted/*.json.

Static Cypher (one block per accepted claim) is what bootstrap.py replays, so the claim JSON
stays the source of truth and this script is how a migration is reproduced when a field is
added. Run:  uv run python scripts/generate_graph_backfill.py [output.cypher]

Options: --claims-dir DIR (default claims/accepted), --only C0009,C0010 (just those claims, no global
statements, for a targeted migration), --out FILE, --check (exit 1 if FILE differs from regenerated output).
Claims with semantic_triple null (a claim without a triple, DESIGN.md A7) are written
from related_nodes as Claim nodes with HAS_OBJECT links and NO direct edge.
Migration 009 was generated before claim_only existed and is frozen: do not regenerate it.

Per accepted claim it writes: the flattened semantic_triple and result_polarity on the Claim
node; HAS_SUBJECT / HAS_OBJECT matching the CURRENT triple (stale ones removed); removal of the
claim from every direct edge that is not its current (subject, predicate, object, polarity);
and the polarity-keyed coalesced direct edge with biolink_predicate and qualifiers from
edge_constraints.yaml predicate_mapping. Only claims in claims/accepted/ are touched.
"""
import glob
import json
import argparse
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
PROT = {"UniProtKB:P21359": "Neurofibromin", "UniProtKB:P01112": "HRAS"}
# Nodes the migration may CREATE, because Otto's re-grounding (#138, #149) points a direct edge at them and nothing in the
# graph has them yet. Keyed on the schema's unique_on (Protein name), CURIE property alongside. Anything not listed here is
# never created: a node that is missing is reported and its link is skipped (MATCH finds nothing).
CREATE_NODES = {"UniProtKB:P01112": ("Protein", "name", "HRAS", "uniprot_id", "P01112")}
# Entities that must exist for a claim_only link but have no node (yet): IRA1 is not in the graph, see issue 28 for yeast genes.
NOT_IN_GRAPH = {"UniProtKB:P18963"}
YEAST = {"NCBIGene:852437", "NCBIGene:854073", "NCBIGene:855625"}  # no hgnc_id, so no Gene node (issue 28)


def q(s):
    # no semicolons in strings or comments: bootstrap.py splits on them
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'").replace(";", ",").replace("\n", " ") + "'"


def node(label, curie):
    """(label, key, value) of the graph node for an entity, or None if it has no node."""
    if curie in YEAST or curie in NOT_IN_GRAPH:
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


def claim_only_statements(c):
    """Layer 2 only: Claim node plus one HAS_OBJECT per related_node, no HAS_SUBJECT, no direct edge."""
    cid = c["claim_id"]
    cm = f"(c:Claim {{claim_id: {q(cid)}, status: 'accepted'}})"
    nodes, seen = [], set()
    for r in c["related_nodes"]:
        n = node(r["label"], r["identifier"])
        if n and (n[0], n[2]) not in seen:
            seen.add((n[0], n[2]))
            nodes.append(n)
    out = [f"MATCH {cm}\nSET c.graph_representation = 'claim_only', c.result_polarity = 'positive',\n"
           "    c.subject = null, c.subject_id = null, c.predicate = null, c.object = null, c.object_id = null",
           f"MATCH {cm}-[h:HAS_SUBJECT]->()\nDELETE h"]
    keep = " AND ".join(f"NOT {test(n, 'n')}" for n in nodes)
    out.append(f"MATCH {cm}-[h:HAS_OBJECT]->(n)\nWHERE {keep}\nDELETE h")
    for r in c["related_nodes"]:   # Drug nodes get the CHEBI CURIE the writer resolves related_nodes by
        n = node(r["label"], r["identifier"])
        if n and n[0] == "Drug":
            out.insert(1, f"MATCH {pat(n, 'd')}\nSET d.chebi_id = {q(r['identifier'])}")
    for n in nodes:
        out.append(f"MATCH {cm}, {pat(n, 'o')}\nMERGE (c)-[:HAS_OBJECT]->(o)")
    # a claim that used to have a direct edge leaves it (the edge is kept, possibly with n_claims 0)
    out.append(f"MATCH {cm}\nMATCH ()-[old]->()\nWHERE c.claim_id IN coalesce(old.claim_ids, [])\n"
               "SET old.claim_ids = [x IN old.claim_ids WHERE x <> c.claim_id]\nWITH old\nSET old.n_claims = size(old.claim_ids)")
    return out


def main(out, claims_dir, only, check, title="", delete_empty=()):
    spec = yaml.safe_load(SPEC.read_text())
    edge_types = spec["edge_types"]
    stmts, report, created, skipped = [], [], set(), []
    types = ", ".join(q(t) for t in CHANGED_V21)

    if not only:
        # 1. every coalesced edge, and every edge of a changed-mapping type, gets the default polarity
        stmts.append(
            f"MATCH ()-[r]->()\nWHERE (r.claim_ids IS NOT NULL OR type(r) IN [{types}]) AND r.result_polarity IS NULL\n"
            "SET r.result_polarity = 'positive'")
    # every accepted Claim node carries graph_representation (default direct_edge), claim_only claims override below.
    # A full run backfills every accepted claim. A targeted --only run is limited to the listed claims, because its
    # header promises it touches only those (the global form was in migrations 010, 011 and 012, a no-op there
    # because every accepted claim already had the property, but those files are applied and stay as they are).
    only_filter = f" AND c.claim_id IN [{', '.join(q(x) for x in sorted(only))}]" if only else ""
    stmts.append(f"MATCH (c:Claim {{status: 'accepted'}})\nWHERE c.graph_representation IS NULL{only_filter}\nSET c.graph_representation = 'direct_edge'")

    for f in sorted(glob.glob(str(Path(claims_dir) / "*.json"))):
        c = json.load(open(f))
        if only and c["claim_id"] not in only:
            continue
        if c["status"] != "accepted":
            raise SystemExit(f"{c['claim_id']} is in the claims folder but status is {c['status']}")
        cid, t = c["claim_id"], c["semantic_triple"]
        for r in c["related_nodes"] + ([{"identifier": t["object_id"]}] if t else []):
            if r["identifier"] in CREATE_NODES and r["identifier"] not in created:
                lab, key, val, cprop, cval = CREATE_NODES[r["identifier"]]
                created.add(r["identifier"])
                stmts.append(f"MERGE (n:{lab} {{{key}: {q(val)}}})\nSET n.{cprop} = {q(cval)}")
        for r in c["related_nodes"]:
            if r["identifier"] in YEAST or r["identifier"] in NOT_IN_GRAPH:
                skipped.append((cid, r["label"], r["identifier"]))
        if t is None:
            if not c.get("related_nodes"):
                raise SystemExit(f"{cid}: semantic_triple is null and related_nodes is empty")
            stmts += claim_only_statements(c)
            report.append((cid, None, None, "claim only"))
            continue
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

    # 2b. Explicit deletion of EMPTY edges of a retired type (--delete-empty-edges). The claim path keeps an emptied
    #     edge at n_claims 0 (it may be a seed edge), so removing one has to be asked for by type. Only an edge with no
    #     claim_ids is deleted, so an edge that still carries a claim is never touched. Runs after the claim statements
    #     above, which are what empty the edge, and is idempotent (a second run finds nothing).
    for t in delete_empty:
        stmts.append(f"MATCH ()-[r:{t}]->()\nWHERE coalesce(size(r.claim_ids), 0) = 0\nDELETE r")

    # 3. Biolink fields on every edge of a type whose mapping changed in v2.1, including seed edges
    for pred in ([] if only else CHANGED_V21):
        bio, qual = mapping(spec, pred)
        stmts.append(f"MATCH ()-[r:{pred}]->()\nSET r.biolink_predicate = {q(bio)}\nSET r += {cypher_map(qual)}")

    num = Path(out).name[:3]
    if delete_empty:
        leave_line = ("// A claim that is no longer on a direct edge is removed from it. Edges of the retired type(s) " + ", ".join(delete_empty)
                      + " left with no claim_ids are then DELETED (explicit, --delete-empty-edges).\n"
                      "// Any other emptied edge is KEPT with n_claims 0, it may be a seed edge.\n")
    else:
        leave_line = "// A claim that is no longer on a direct edge is removed from it (the emptied edge is KEPT with n_claims 0, it may be a seed edge).\n"
    # Every header branch must say what the deletion does when --delete-empty-edges is used, so the header never
    # contradicts the statements below it. Empty when the option is not used, so default output is unchanged.
    cleanup_line = ("// --delete-empty-edges " + ",".join(delete_empty) + ": after the claim statements, every edge of that type with no claim_ids is DELETED\n"
                    "// (explicit, the claim path alone would keep it at n_claims 0). This overrides any 'kept with n_claims 0' remark above for that type.\n"
                    if delete_empty else "")
    if only and title:
        hdr = (f"// Migration {num}: {title}\n"
               f"// GENERATED by scripts/generate_graph_backfill.py --only {','.join(sorted(only))} from the claim files - regenerate, do not hand edit.\n"
               "// Idempotent. Touches only the listed Claim nodes and only while their status is accepted. ABOUT edges are left alone.\n"
               + leave_line +
               "// Nodes are only ever CREATED where the generator lists them (CREATE_NODES). Every other link is a MATCH, so a node that\n"
               "// is missing means the link is not written, and it is picked up when the node exists and this migration is replayed.\n"
               + "".join(f"// NOT IN GRAPH, link skipped: {c_} {l_} {i_}\n" for c_, l_, i_ in skipped) + "\n")
    elif only:
        hdr = (
            f"// Migration {num}: SPRINT outcome representation, phase 3 of issue 137 (claim_contract.yaml v2.4).\n"
            f"// GENERATED by scripts/generate_graph_backfill.py --only {','.join(sorted(only))} from the claim files - regenerate, do not hand edit.\n"
            "// Idempotent. Touches only the listed Claim nodes and only while their status is accepted.\n"
            "// direct_edge claims: the claim is removed from any direct edge that is not its current one and written onto its current\n"
            "// polarity-keyed edge.\n"
            "// claim_only claims: semantic_triple is null, so the Claim keeps HAS_OBJECT links to each related node, loses HAS_SUBJECT\n"
            "// and its flattened triple properties, is removed from every direct edge, and gets no direct edge.\n"
            "// graph_representation direct_edge is stamped on every accepted Claim that has none. ABOUT edges are left alone.\n"
            + cleanup_line + "\n")
    else:
        hdr = (
            f"// Migration {num}: bring the live graph in line with edge_constraints.yaml v2.1 (issues 92 and 93).\n"
            "// GENERATED by scripts/generate_graph_backfill.py from claims/accepted/ - do not hand edit, regenerate.\n"
            "// Idempotent. Touches only Claim nodes whose claim_id is in claims/accepted/ and whose status is accepted.\n"
            "// (1) result_polarity positive on every coalesced edge and on every edge of ENCODES, TARGETS, ACTIVATES, INHIBITS.\n"
            "// (2) per claim: current semantic_triple and result_polarity on the Claim node, stale HAS_SUBJECT and HAS_OBJECT\n"
            "//     removed, the claim removed from any direct edge that is not its current one (retired ASSOCIATED_WITH edges\n"
            "//     are kept with n_claims 0 because they may be seed edges), and the polarity-keyed coalesced edge written\n"
            "//     with biolink_predicate and qualifiers. Triples illegal under edge_constraints.yaml get no direct edge.\n"
            "// (3) biolink_predicate and qualifiers refreshed on all edges of the four types whose mapping changed.\n"
            "// ABOUT edges are left alone. No source_tier or cited_pmids fields are written.\n"
            + cleanup_line + "\n")
    text = hdr + ";\n\n".join(stmts) + ";\n"
    if check:
        same = Path(out).exists() and Path(out).read_text() == text
        print(f"{out}: {'matches' if same else 'DIFFERS from'} the migration regenerated from {claims_dir}")
        sys.exit(0 if same else 1)
    Path(out).write_text(text)
    print(f"wrote {out}: {len(stmts)} statements for {len(report)} accepted claims")
    print("direct edge:", sum(1 for r in report if r[3] == "direct edge"), "| no direct edge:",
          [r[0] for r in report if r[3] != "direct edge"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, help="explicit on purpose: migrations 009 and earlier are frozen")
    ap.add_argument("--claims-dir", default=str(ROOT / "claims" / "accepted"))
    ap.add_argument("--only", default="", help="comma separated claim ids")
    ap.add_argument("--title", default="", help="header line for a targeted migration (default: the 010 SPRINT wording)")
    ap.add_argument("--delete-empty-edges", default="", help="comma separated relationship types: after the claim statements delete every edge of that type that has no claim_ids")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    main(a.out, a.claims_dir, {x for x in a.only.split(",") if x}, a.check, a.title,
         tuple(x for x in a.delete_empty_edges.split(",") if x))
