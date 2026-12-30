#!/usr/bin/env python3
"""Update the README.md swarm-progress stats block and regenerate claims/provenance.csv.

Sources of truth:
  - Accepted/pending claim counts: filesystem (claims/accepted/*.json, claims/pending/*.json)
  - Unique triples: distinct (subject_id, predicate, object_id, result_polarity) edges across
    accepted claims that carry a non-null semantic_triple (matches scripts/build_graph.py)
  - Papers processed: unique source_pmid / source_doi values across ALL claim files
    (ground truth — derived from the claims themselves, not from queue.md)
  - Knowledge graph counts (second README table): computed directly from scripts/build_graph.py
    load_inputs(validate=False) + make_plan() merged with knowledge-graph/seeds/0*.cypher
    (exact parity with the built graph, zero database required)
  - Provenance: claims/provenance.csv maps each paper to the accepted claims it generated

Usage:
    cd ~/repos/nf1-swarm && uv run python scripts/update_stats.py
"""
from __future__ import annotations

import csv
import importlib.util
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT       = Path(__file__).parent.parent
README          = REPO_ROOT / "README.md"
CLAIMS_ACCEPTED        = REPO_ROOT / "claims" / "accepted"
CLAIMS_PENDING         = REPO_ROOT / "claims" / "pending"
CLAIMS_REJECTED        = REPO_ROOT / "claims" / "rejected"
ASSERTIONS_ACCEPTED    = REPO_ROOT / "assertions" / "accepted"
ASSERTIONS_PENDING     = REPO_ROOT / "assertions" / "pending"
ASSERTIONS_REJECTED    = REPO_ROOT / "assertions" / "rejected"
QUESTIONS_BACKLOG      = REPO_ROOT / "questions" / "backlog.jsonl"
QUESTIONS_MINED_PAPERS = REPO_ROOT / "questions" / "mined_papers.csv"
PROVENANCE_CSV         = REPO_ROOT / "claims" / "provenance.csv"

_SEED_NODE_RE = re.compile(
    r"MERGE\s+\((\w+):(\w+)\s*\{\s*id\s*:\s*'([^']+)'\s*\}\)",
)
_SEED_NAME_RE = re.compile(
    r"\b\w+\.(?:name|symbol)\s*=\s*'([^']+)'",
)
_SEED_EDGE_RE = re.compile(
    r"MATCH\s+\(\w+:(\w+)\s*\{\s*id\s*:\s*'([^']+)'\s*\}\)\s*,\s*"
    r"\(\w+:(\w+)\s*\{\s*id\s*:\s*'([^']+)'\s*\}\)\s*"
    r"MERGE\s+\(\w+\)-\[(?:\w+)?:(\w+)(?:\s*\{([^}]*)\})?\]->\(\w+\)",
    re.DOTALL,
)
_POLARITY_RE = re.compile(r"result_polarity\s*:\s*'([^']+)'")


def _load_build_graph():
    p = Path(__file__).resolve().parent / "build_graph.py"
    spec = importlib.util.spec_from_file_location("nf1_build_graph_stats", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_seed_graph(seed_files: list[Path], entity_labels: set[str], bg) -> dict:
    """Extract seed entity nodes, human-readable names, and entity-to-entity edges from 0*.cypher."""
    entities: dict[str, str] = {}
    names: dict[str, str] = {}
    edges: dict[tuple[str, str, str, str], dict] = {}

    for sf in seed_files:
        for st in bg.split_statements(sf):
            m_node = _SEED_NODE_RE.search(st)
            if m_node:
                _var, label, ident = m_node.groups()
                if label in entity_labels:
                    entities[ident] = label
                    m_name = _SEED_NAME_RE.search(st)
                    if m_name:
                        names[ident] = m_name.group(1)
                continue

            m_edge = _SEED_EDGE_RE.search(st)
            if m_edge:
                sl, sid, ol, oid, pred, prop_str = m_edge.groups()
                if sl in entity_labels and ol in entity_labels:
                    m_pol = _POLARITY_RE.search(prop_str or "")
                    pol = m_pol.group(1) if m_pol else "positive"
                    key = (sid, pred, oid, pol)
                    edges[key] = {
                        "subject": sid,
                        "predicate": pred,
                        "object": oid,
                        "polarity": pol,
                        "slabel": sl,
                        "olabel": ol,
                        "claim_ids": [],
                        "source": "seed",
                    }
    return {"entities": entities, "names": names, "edges": edges}


def compute_graph_stats(root: Path = REPO_ROOT) -> dict:
    """Compute exact knowledge graph node/edge counts and biological network data without a DB."""
    bg = _load_build_graph()
    inp = bg.load_inputs(root=root, validate=False)
    plan = bg.make_plan(inp)

    seed = parse_seed_graph(plan["seed_files"], plan["entity_labels"], bg)

    # Merge entities (plan + seeds)
    all_entities: dict[str, str] = dict(seed["entities"])
    all_entities.update(plan["entities"])

    # Merge human-readable names (seed names take precedence, then entity_names.csv)
    all_names: dict[str, str] = dict(plan["names"])
    all_names.update(seed["names"])

    # Merge typed biological edges (seed + summary edges coalesced on (s, pred, o, polarity))
    bio_edges_map: dict[tuple[str, str, str, str], dict] = dict(seed["edges"])
    for e in plan["edges"]:
        key = (e["subject"], e["predicate"], e["object"], e["polarity"])
        bio_edges_map[key] = {
            "subject": e["subject"],
            "predicate": e["predicate"],
            "object": e["object"],
            "polarity": e["polarity"],
            "slabel": e["slabel"],
            "olabel": e["olabel"],
            "claim_ids": list(e["claim_ids"]),
            "source": "claim+seed" if key in seed["edges"] else "claim",
        }
    bio_edges = list(bio_edges_map.values())

    n_claims = len(plan["claims"])
    n_pubs = len(plan["publications"])
    n_assertions = count_accepted_assertions(root / "assertions" / "accepted")
    n_entities = len(all_entities)
    n_entity_links = sum(len(c["links"]) for c in plan["claims"])
    n_bio_edges = len(bio_edges)

    nodes_by_label = Counter(all_entities.values())
    if n_claims:
        nodes_by_label["Claim"] = n_claims
    if n_pubs:
        nodes_by_label["Publication"] = n_pubs
    if n_assertions:
        nodes_by_label["Assertion"] = n_assertions

    edges_by_predicate = Counter(e["predicate"] for e in bio_edges)

    return {
        "total_nodes": n_entities + n_claims + n_pubs + n_assertions,
        "biological_entities": n_entities,
        "claims": n_claims,
        "publications": n_pubs,
        "assertions": n_assertions,
        "total_edges": n_bio_edges + n_entity_links + n_claims,
        "typed_biological_edges": n_bio_edges,
        "entity_links": n_entity_links,
        "nodes_by_label": dict(nodes_by_label),
        "edges_by_predicate": dict(edges_by_predicate),
        "entities": all_entities,
        "names": all_names,
        "bio_edges": bio_edges,
    }


def load_all_claims() -> list[dict]:
    """Load every claim JSON from accepted/, pending/ and rejected/."""
    claims = []
    for directory in (CLAIMS_ACCEPTED, CLAIMS_PENDING, CLAIMS_REJECTED):
        for f in sorted(directory.glob("*.json")):
            try:
                claims.append(json.loads(f.read_text()))
            except json.JSONDecodeError:
                pass
    return claims


def count_json(directory: Path) -> int:
    return sum(1 for _ in directory.glob("*.json"))


def build_provenance(claims: list[dict]) -> list[tuple[str, str, str]]:
    """Return rows for ACCEPTED claims only: (source_pmid, source_doi, claim_id)."""
    rows = [
        (
            c.get("source_pmid") or "",
            c.get("source_doi") or "",
            c.get("claim_id", ""),
        )
        for c in claims
        if c.get("status") == "accepted"
    ]
    return sorted(rows, key=lambda r: (r[0] or r[1], r[2]))


def unique_papers(claims: list[dict]) -> int:
    """Count distinct papers that have at least one claim file, by PMID (preferred) or DOI."""
    seen = {c.get("source_pmid") or c.get("source_doi") for c in claims}
    seen.discard(None)
    seen.discard("")
    return len(seen)


def unique_triples(claims: list[dict]) -> int:
    """Count distinct (subject_id, predicate, object_id, polarity) triples across accepted claims."""
    seen: set[tuple[str, str, str, str]] = set()
    for c in claims:
        if c.get("status") != "accepted":
            continue
        t = c.get("semantic_triple")
        if not isinstance(t, dict):
            continue
        subj = t.get("subject_id")
        pred = t.get("predicate")
        obj = t.get("object_id")
        if subj and pred and obj:
            pol = t.get("result_polarity") or "positive"
            seen.add((subj, pred, obj, pol))
    return len(seen)


def write_provenance(rows: list[tuple]) -> None:
    with open(PROVENANCE_CSV, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["source_pmid", "source_doi", "claim_id"])
        writer.writerows(rows)


# Rough estimate of total NF1 publications indexed in PubMed (used for README progress %).
# Derived 2026-12-17 via NCBI E-utilities esearch (no live query needed on each run):
#   ("Neurofibromatosis 1"[MeSH Terms] OR "neurofibromatosis type 1"[Title/Abstract]
#    OR "neurofibromatosis 1"[Title/Abstract] OR "NF1"[Title]) -> 16,058 articles
# Consistent with Hallan et al. (2022) Cureus (PMID:35481324, PMC9034899), which found
# 13,599 NF1 documents in Scopus as of June 2020. Rounded to 16,000 as a rough denominator.
ESTIMATED_NF1_PUBMED_TOTAL = 16_000


def format_papers_processed(papers: int, estimated_total: int = ESTIMATED_NF1_PUBMED_TOTAL) -> str:
    """Format the README Papers processed cell with a rough % of all NF1 PubMed articles."""
    pct = (100.0 * papers / estimated_total) if estimated_total > 0 else 0.0
    return f"{papers} (~{pct:.1f}%)"


ASSERTION_VERDICTS = ("established", "supported", "conflicting", "refuted", "insufficient")
QUESTION_STATUS_ORDER = (
    "ready",
    "raw",
    "queued",
    "pending",
    "candidate",
    "merged",
    "dropped",
    "duplicate",
    "rejected",
)


def count_question_papers(csv_path: Path = QUESTIONS_MINED_PAPERS) -> int:
    """Count distinct papers recorded in questions/mined_papers.csv by normalized PMID."""
    if not csv_path.is_file():
        return 0
    seen: set[str] = set()
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw = (row.get("pmid") or "").strip()
            if not raw:
                continue
            norm = re.sub(r"^PMID:\s*", "", raw, flags=re.IGNORECASE)
            if norm:
                seen.add(norm)
    return len(seen)


def count_questions(backlog_path: Path = QUESTIONS_BACKLOG) -> dict[str, int]:
    """Count questions in questions/backlog.jsonl by status plus total."""
    counts: Counter[str] = Counter()
    total = 0
    if backlog_path.is_file():
        with open(backlog_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                total += 1
                status = str(obj.get("status") or "").strip()
                if status:
                    counts[status] += 1
    result: dict[str, int] = {"total": total}
    for status in QUESTION_STATUS_ORDER:
        if status in ("ready", "raw") or counts.get(status, 0) > 0:
            result[status] = counts.get(status, 0)
    for status in sorted(counts):
        if status not in result:
            result[status] = counts[status]
    return result


def format_question_counts(question_counts: dict[str, int] | None) -> str:
    """Format total questions with a clean status breakdown."""
    if not question_counts:
        return "0"
    total = question_counts.get("total", 0)
    if total == 0:
        return "0"
    parts: list[str] = []
    seen: set[str] = set()
    for status in QUESTION_STATUS_ORDER:
        val = question_counts.get(status, 0)
        if val > 0 or (status in ("ready", "raw") and status in question_counts):
            parts.append(f"{val} {status}")
            seen.add(status)
    for status in sorted(k for k in question_counts if k != "total" and k not in seen):
        val = question_counts[status]
        if val > 0:
            parts.append(f"{val} {status}")
    if not parts:
        return str(total)
    return f"{total} ({' · '.join(parts)})"


def count_assertions_by_verdict(folder: Path = ASSERTIONS_ACCEPTED) -> dict[str, int]:
    """Count active accepted Assertions (status == 'accepted') by scientific verdict."""
    counts = {v: 0 for v in ASSERTION_VERDICTS}
    total = 0
    if folder.is_dir():
        for fpath in folder.rglob("A*.json"):
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict) and data.get("status") == "accepted":
                verdict = data.get("verdict")
                if verdict in counts:
                    counts[verdict] += 1
                total += 1
    counts["total"] = total
    return counts


def count_accepted_assertions(folder: Path = ASSERTIONS_ACCEPTED) -> int:
    """Count active accepted Assertions (status == 'accepted') in assertions/accepted/<verdict>/."""
    return count_assertions_by_verdict(folder)["total"]


def build_assertion_stats_block(
    verdict_counts: dict[str, int],
    question_papers: int = 0,
    question_counts: dict[str, int] | None = None,
    pending_assertions: int = 0,
    rejected_assertions: int = 0,
) -> str:
    est = verdict_counts.get("established", 0)
    sup = verdict_counts.get("supported", 0)
    conf = verdict_counts.get("conflicting", 0)
    ref = verdict_counts.get("refuted", 0)
    ins = verdict_counts.get("insufficient", 0)
    total = verdict_counts.get("total", est + sup + conf + ref + ins)
    qc = question_counts or {}
    q_total = qc.get("total", 0)
    q_raw = qc.get("raw", 0)
    q_ready = qc.get("ready", 0)
    q_merged = qc.get("merged", 0)
    q_dropped = qc.get("dropped", 0)
    return "\n".join([
        "<!-- ASSERTION_STATS_START -->",
        "#### Questions Backlog",
        "",
        "| 📄 Papers mined | ❓ Total questions | 🟡 Raw | 🟢 Ready | 🔀 Merged | 🗑️ Dropped |",
        "|:---------------:|:------------------:|:------:|:--------:|:---------:|:----------:|",
        f"| {question_papers} | {q_total} | {q_raw} | {q_ready} | {q_merged} | {q_dropped} |",
        "",
        "> **❓ What is a question?** A specific open scientific question mined from primary paper Discussions/Conclusions (or submitted by researchers) and tracked in [`questions/backlog.jsonl`](questions/backlog.jsonl).",
        ">",
        "> **🟡 Raw:** Newly extracted question awaiting curation, ontology grounding, and deduplication by Otto.",
        ">",
        "> **🟢 Ready:** Curated, grounded to canonical biological CURIEs, and queued for Stan to synthesize into an Assertion.",
        ">",
        "> **🔀 Merged:** Near-duplicate question folded into an existing canonical question (original provenance preserved).",
        ">",
        "> **🗑️ Dropped:** Out-of-scope, unanswerable, or non-NF1 question archived without deletion for full auditability.",
        "",
        "#### Assertions & Verdicts",
        "",
        "| ✅ Established | 📈 Supported | ⚖️ Conflicting | ❌ Refuted | 🔍 Insufficient (Gaps) | 📊 Accepted | ⏳ Pending | 🚫 Rejected |",
        "|:--------------:|:------------:|:--------------:|:----------:|:----------------------:|:-----------:|:----------:|:-----------:|",
        f"| {est} | {sup} | {conf} | {ref} | {ins} | {total} | {pending_assertions} | {rejected_assertions} |",
        "",
        "> **💡 What is an assertion?** An evidence-graded synthesis answering one scientific question by weighing all relevant accepted claims across independent studies — including null and contradictory results — with an explicit scope and verdict.",
        ">",
        "> **✅ Established:** Replicated across genuinely independent studies (`≥ 2`) with no unexplained contrary evidence.",
        ">",
        "> **📈 Supported:** Supported by credible independent evidence (or a single strong scoped study) with explicit limits named.",
        ">",
        "> **⚖️ Conflicting:** Credible evidence on both sides, with disagreement explained by scope, cohort, or design rather than averaged away.",
        ">",
        "> **❌ Refuted:** The weight of independent evidence is against the proposition.",
        ">",
        "> **🔍 Insufficient (Gaps):** Too little or too dependent evidence in the corpus to answer the question — recorded under `assertions/accepted/insufficient/` as a verified NF1 knowledge gap.",
        "<!-- ASSERTION_STATS_END -->",
    ])


def build_stats_block(
    accepted: int,
    triples: int,
    pending: int,
    papers: int,
    updated: str,
) -> str:
    papers_cell = format_papers_processed(papers)
    return "\n".join([
        "<!-- STATS_START -->",
        "| 🧬 Accepted claims | 🔗 Unique triples | ⏳ Pending claims | 📄 Papers processed | 🕐 Updated |",
        "|:-----------------:|:-----------------:|:-----------------:|:-------------------:|:----------:|",
        f"| {accepted} | {triples} | {pending} | {papers_cell} | {updated} |",
        "<!-- STATS_END -->",
    ])


def build_graph_stats_block(graph_stats: dict) -> str:
    return "\n".join([
        "<!-- GRAPH_STATS_START -->",
        "| 🕸️ Total nodes | 🧪 Biological entities | 🔀 Total edges | 🧭 Typed biological edges | 🔖 Entity links |",
        "|:--------------:|:----------------------:|:--------------:|:-------------------------:|:---------------:|",
        (
            f"| {graph_stats['total_nodes']} "
            f"| {graph_stats['biological_entities']} "
            f"| {graph_stats['total_edges']} "
            f"| {graph_stats['typed_biological_edges']} "
            f"| {graph_stats['entity_links']} |"
        ),
        "<!-- GRAPH_STATS_END -->",
    ])


def main() -> int:
    text = README.read_text()
    if "<!-- STATS_START -->" not in text or "<!-- STATS_END -->" not in text:
        print("ERROR: README.md missing <!-- STATS_START --> / <!-- STATS_END --> anchors",
              file=sys.stderr)
        return 1
    if "<!-- GRAPH_STATS_START -->" not in text or "<!-- GRAPH_STATS_END -->" not in text:
        print("ERROR: README.md missing <!-- GRAPH_STATS_START --> / <!-- GRAPH_STATS_END --> anchors",
              file=sys.stderr)
        return 1
    if "<!-- ASSERTION_STATS_START -->" not in text or "<!-- ASSERTION_STATS_END -->" not in text:
        print("ERROR: README.md missing <!-- ASSERTION_STATS_START --> / <!-- ASSERTION_STATS_END --> anchors",
              file=sys.stderr)
        return 1

    claims     = load_all_claims()
    provenance = build_provenance(claims)
    write_provenance(provenance)

    accepted            = count_json(CLAIMS_ACCEPTED)
    verdict_counts      = count_assertions_by_verdict(ASSERTIONS_ACCEPTED)
    assertions          = verdict_counts["total"]
    pending_assertions  = count_json(ASSERTIONS_PENDING)
    rejected_assertions = count_json(ASSERTIONS_REJECTED)
    question_papers     = count_question_papers(QUESTIONS_MINED_PAPERS)
    question_counts     = count_questions(QUESTIONS_BACKLOG)
    triples             = unique_triples(claims)
    pending             = count_json(CLAIMS_PENDING)
    papers              = unique_papers(claims)
    updated             = datetime.now(timezone.utc).strftime("%Y-%m-%d UTC")
    gstats              = compute_graph_stats(REPO_ROOT)

    new_stats_block     = build_stats_block(accepted, triples, pending, papers, updated)
    new_assertion_block = build_assertion_stats_block(
        verdict_counts,
        question_papers=question_papers,
        question_counts=question_counts,
        pending_assertions=pending_assertions,
        rejected_assertions=rejected_assertions,
    )
    new_graph_block     = build_graph_stats_block(gstats)
    new_text = re.sub(
        r"<!-- STATS_START -->.*?<!-- STATS_END -->",
        new_stats_block,
        text,
        flags=re.DOTALL,
    )
    new_text = re.sub(
        r"<!-- ASSERTION_STATS_START -->.*?<!-- ASSERTION_STATS_END -->",
        new_assertion_block,
        new_text,
        flags=re.DOTALL,
    )
    new_text = re.sub(
        r"<!-- GRAPH_STATS_START -->.*?<!-- GRAPH_STATS_END -->",
        new_graph_block,
        new_text,
        flags=re.DOTALL,
    )

    README.write_text(new_text)
    print(f"README: accepted={accepted} assertions={assertions} triples={triples} pending={pending} papers={papers} date={updated}")
    print(
        f"Questions: papers={question_papers} total={question_counts['total']} "
        f"ready={question_counts.get('ready', 0)} raw={question_counts.get('raw', 0)}"
    )
    print(
        f"Assertions: accepted={verdict_counts['total']} pending={pending_assertions} rejected={rejected_assertions} "
        f"(established={verdict_counts['established']} supported={verdict_counts['supported']} "
        f"conflicting={verdict_counts['conflicting']} refuted={verdict_counts['refuted']} "
        f"insufficient={verdict_counts['insufficient']})"
    )
    print(
        f"Graph: nodes={gstats['total_nodes']} entities={gstats['biological_entities']} "
        f"edges={gstats['total_edges']} bio_edges={gstats['typed_biological_edges']} "
        f"entity_links={gstats['entity_links']}"
    )
    print(f"Provenance: {len(provenance)} rows → {PROVENANCE_CSV}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
