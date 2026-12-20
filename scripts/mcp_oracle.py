#!/usr/bin/env python3
"""Read-only Model Context Protocol (MCP) Oracle server for the nf1-swarm knowledge graph (issue #1674).

WHY:
  The nf1-swarm knowledge graph compiles thousands of evidence-graded NF1 claims and typed Biolink
  relationships into both LadybugDB (.lbug) and Neo4j, but querying it previously required writing
  raw Cypher or reading JSON files directly. Because ~89% of accepted claims are claim-only
  (linked to entities via HAS_SUBJECT/HAS_OBJECT with verbatim source_quote, evidence_strength,
  and publication provenance), a hybrid MCP toolset lets any MCP client (Claude Desktop, Antigravity,
  Cursor, Hermes) resolve entities, run BM25 full-text search with temporal/strength filters,
  traverse bounded multi-hop biological paths, and run read-only analytical Cypher queries.

WHAT:
  * Schema-driven from scientific-governance/scientific-claim-rules/{node_schemas.yaml,edge_constraints.yaml}
    (zero hardcoded entity labels or Biolink predicate lists).
  * Single GraphBackend protocol with two thin read-only adapters:
      - LadybugBackend (default): read-only connection to a local .lbug file (default
        knowledge-graph/nf1_kg.lbug), using native BM25 FTS over Claim.claim_text with graceful
        fallback when the FTS index is absent.
      - Neo4jBackend (optional): connects via NEO4J_URI and NEO4J_PASSWORD strictly from the
        environment (no defaults) and executes every query inside read-only execute_read transactions.
  * Exposes 7 deterministic, read-only MCP tools returning strict JSON dicts (never prose):
      1. resolve_entity(query, label=None, limit=10, collapse_orthologs=True)
      2. search_claims(query, entity_curies=None, min_strength=None, as_of_year=None, limit=20, expand_synonyms=True)
      3. get_entity_neighborhood(curie, as_of_year=None, limit=25, offset=0)
      4. get_claim(claim_id)
      5. find_paths(source_curie, target_curie, max_hops=3, limit=10)
      6. get_schema()
      7. run_cypher_readonly(query, limit=50)
  * Every claim it returns carries an author-year `citation` with DOI and PubMed links. Authors come from
    Publication.first_author when the graph has it, else from NCBI E-utilities (only the PMID is sent).

WHAT IT DELIBERATELY DOES NOT DO:
  * Never contacts the network except SRI Name Resolver (resolve_entity) and NCBI E-utilities (citations), and
    both only when allow_online_lookup is true.
  * Never mutates LadybugDB, Neo4j, claim JSON files, seeds, or GitHub issues.
  * Never synthesizes prose answers—returns raw structured evidence payloads so the calling LLM
    or researcher can cite exact claim_ids, PMIDs, evidence_strength, and verbatim source_quotes.
  * Never hardcodes or falls back to a default Neo4j password or URI.

SAFETY:
  * LadybugDB opens with read_only=True; Neo4j uses execute_read() transactions only.
  * run_cypher_readonly() strips comments and string literals before rejecting any write/DDL/IO
    clause (CREATE, MERGE, DELETE, DETACH, SET, REMOVE, DROP, ALTER, COPY, LOAD, INSTALL, ATTACH,
    FOREACH, CHECKPOINT, USE) and any non-allowlisted CALL procedure, and enforces a row cap.

USAGE:
  uv run --extra ladybug --extra mcp python scripts/mcp_oracle.py
  uv run --extra ladybug --extra mcp python scripts/mcp_oracle.py --db knowledge-graph/nf1_kg.lbug
  NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=... uv run --extra mcp python scripts/mcp_oracle.py --backend neo4j
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any, Protocol

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "scientific-governance" / "scientific-claim-rules"
DEFAULT_DB = ROOT / "knowledge-graph" / "nf1_kg.lbug"
DEFAULT_CLAIMS_DIR = ROOT / "claims" / "accepted"
SRI_NAME_RESOLVER_URL = "https://name-resolution-sri.renci.org/lookup"

# Common NF1 domain abbreviations expanded during entity resolution
ENTITY_SYNONYMS: dict[str, str] = {
    "pnf": "plexiform neurofibroma",
    "pnfs": "plexiform neurofibroma",
    "cnf": "neurofibroma",
    "cnfs": "neurofibroma",
    "calm": "cafe-au-lait spot",
    "calms": "cafe-au-lait spot",
    "opg": "optic pathway glioma",
    "opgs": "optic pathway glioma",
    "mpnst": "malignant peripheral nerve sheath tumor",
    "mpnsts": "malignant peripheral nerve sheath tumor",
    "erk": "MAPK1",
    "mek": "MAP2K1",
    "ras": "HRAS",
    "nf1": "NF1",
}

# Read-only Cypher validation regexes
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
_STRING_LIT_RE = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:``|[^`])*`")
_FORBIDDEN_CYPHER_RE = re.compile(
    r"\b("
    r"CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|COPY|LOAD|"
    r"INSTALL|UNINSTALL|ATTACH|EXPORT|IMPORT|FOREACH|CHECKPOINT|USE"
    r")\b",
    re.IGNORECASE,
)
_CALL_PROC_RE = re.compile(r"\bCALL\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
_READONLY_CALL_ALLOWLIST = frozenset({
    "query_fts_index",
    "show_tables",
    "table_info",
    "db.labels",
    "db.relationshiptypes",
    "db.propertykeys",
})


class ReadOnlyViolationError(ValueError):
    """Raised when a Cypher query attempts a write, DDL, or disallowed procedure call."""


def validate_readonly_cypher(query: str) -> str:
    """Validate that a Cypher query is strictly read-only. Returns stripped query or raises ReadOnlyViolationError."""
    if not isinstance(query, str) or not query.strip():
        raise ReadOnlyViolationError("Cypher query must be a non-empty string.")
    q = query.strip()

    # Strip comments and string literals before keyword scanning
    cleaned = _BLOCK_COMMENT_RE.sub(" ", q)
    cleaned = _LINE_COMMENT_RE.sub(" ", cleaned)
    cleaned = _STRING_LIT_RE.sub("''", cleaned)

    # Reject multi-statement queries (a semicolon followed by non-whitespace)
    parts = [p.strip() for p in cleaned.split(";") if p.strip()]
    if len(parts) > 1:
        raise ReadOnlyViolationError("Multiple semicolon-separated Cypher statements are not permitted.")

    m = _FORBIDDEN_CYPHER_RE.search(cleaned)
    if m:
        raise ReadOnlyViolationError(f"Write/DDL clause '{m.group(1).upper()}' is forbidden in read-only mode.")

    for cm in _CALL_PROC_RE.finditer(cleaned):
        proc = cm.group(1).lower()
        if proc not in _READONLY_CALL_ALLOWLIST:
            raise ReadOnlyViolationError(
                f"Procedure CALL '{cm.group(1)}' is not in the read-only allowlist."
            )

    return q.rstrip(";").strip()


def load_governance_schema(root: Path = ROOT) -> dict[str, Any]:
    """Load node labels, entity name columns, Biolink predicates, and Claim properties from governance YAML."""
    specs = Path(root) / "scientific-governance" / "scientific-claim-rules"
    node_schemas = yaml.safe_load((specs / "node_schemas.yaml").read_text(encoding="utf-8"))["node_schemas"]
    edge_types = yaml.safe_load((specs / "edge_constraints.yaml").read_text(encoding="utf-8"))["edge_types"]

    entity_labels = sorted(lbl for lbl, spec in node_schemas.items() if "id" in spec.get("required", []))
    name_cols_by_label: dict[str, list[str]] = {}
    for lbl in entity_labels:
        spec = node_schemas[lbl]
        all_cols = list(spec.get("required", [])) + list(spec.get("optional", []))
        preferred = [c for c in ("name", "symbol", "title", "hgvs_protein", "hgvs_cdna", "nct_id", "hpo_id", "id") if c in all_cols]
        name_cols_by_label[lbl] = preferred or ["id"]

    bio_predicates = sorted(pred for pred, spec in edge_types.items() if spec.get("biolink_predicate"))
    claim_spec = node_schemas["Claim"]

    return {
        "node_schemas": node_schemas,
        "edge_types": edge_types,
        "entity_labels": entity_labels,
        "all_node_labels": sorted(node_schemas.keys()),
        "name_cols_by_label": name_cols_by_label,
        "bio_predicates": bio_predicates,
        "claim_properties": {
            "required": list(claim_spec.get("required", [])),
            "optional": list(claim_spec.get("optional", [])),
        },
    }


def _format_pmid(raw: Any) -> str | None:
    """Normalize a bare or prefixed PubMed ID to `'PMID:<digits>'` (or None if empty)."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    return s if s.upper().startswith("PMID:") else f"PMID:{s}"


def _parse_year(val: Any) -> int | None:
    """Extract a 4-digit integer year from an int or ISO date string, returning None if unparseable."""
    if val is None:
        return None
    if isinstance(val, int):
        return val
    s = str(val).strip()
    if len(s) >= 4 and s[:4].isdigit():
        return int(s[:4])
    return None


def _load_source_quote(claims_dir: Path | None, claim_id: str) -> str | None:
    """Read verbatim `source_quote` from `claims/accepted/<claim_id>.json` if present, else None."""
    if claims_dir is None or not claim_id:
        return None
    p = claims_dir / f"{claim_id}.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        q = data.get("source_quote")
        return str(q) if q is not None else None
    except (OSError, ValueError):
        return None


def sri_name_lookup(query: str, *, limit: int = 10, timeout: float = 3.0) -> list[str]:
    """Query SRI Name Resolver for candidate CURIEs matching free-text synonyms; returns [] on any error."""
    q = query.strip()
    if not q:
        return []
    try:
        resp = requests.get(
            SRI_NAME_RESOLVER_URL,
            params={"string": q, "limit": limit},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        payload = resp.json()
        if not isinstance(payload, list):
            return []
        curies: list[str] = []
        seen: set[str] = set()
        for item in payload:
            if isinstance(item, dict):
                cid = item.get("curie")
                if isinstance(cid, str) and cid and cid not in seen:
                    seen.add(cid)
                    curies.append(cid)
        return curies
    except Exception:
        return []


PUBMED_ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
HUMAN_TAXON = "NCBITaxon:9606"

# Equivalent terms for claim-text search. Claims keep the paper's own wording, so a search for one term misses
# claims that use another; search_claims also runs the query with each equivalent substituted in.
CLAIM_QUERY_SYNONYMS: list[list[str]] = [
    ["malignant peripheral nerve sheath tumor", "MPNST"],
    ["juvenile myelomonocytic leukemia", "JMML"],
    ["GTPase-activating protein", "GAP"],
    ["GAP-related domain", "GRD"],
    ["plexiform neurofibroma", "pNF"],
    ["cutaneous neurofibroma", "cNF"],
    ["optic pathway glioma", "OPG"],
    ["cafe-au-lait", "café-au-lait", "CALM"],
    ["Lisch nodule", "iris hamartoma"],
    ["neurofibromin", "NF1 protein"],
    ["selumetinib", "AZD6244", "Koselugo"],
    ["mirdametinib", "PD-0325901", "Gomekli"],
    ["trametinib", "Mekinist"],
    ["MEK", "MAP2K1"],
    ["ERK", "MAPK"],
]
_MAX_QUERY_VARIANTS = 8


def expand_claim_query(query: str) -> list[str]:
    """Return `query` first, then one variant per equivalent term from `CLAIM_QUERY_SYNONYMS` that it contains."""
    q = query.strip()
    variants = [q] if q else []
    if not q:
        return variants
    for group in CLAIM_QUERY_SYNONYMS:
        for term in group:
            pat = re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w])", re.IGNORECASE)
            if not pat.search(q):
                continue
            for alt in group:
                if alt.lower() == term.lower():
                    continue
                v = pat.sub(alt, q)
                if v not in variants:
                    variants.append(v)
            break
    return variants[:_MAX_QUERY_VARIANTS]


def _surname(author_name: str) -> str:
    """Return the family name from a PubMed author string such as 'Pasmant E' or 'van der Berg AB'."""
    parts = author_name.split()
    if len(parts) > 1 and parts[-1].isupper() and len(parts[-1]) <= 3:
        return " ".join(parts[:-1])
    return author_name


def format_citation(
    authors: list[str] | None,
    year: Any,
    doi: str | None,
    pmid: str | None,
) -> dict[str, Any]:
    """Build an author-year citation ('Smith, 2001', 'Smith & Jones, 2001', 'Smith et al., 2001') with DOI and PubMed links."""
    yr = _parse_year(year)
    names = [_surname(a) for a in (authors or []) if a]
    if len(names) >= 3:
        who = f"{names[0]} et al."
    elif len(names) == 2:
        who = f"{names[0]} & {names[1]}"
    elif names:
        who = names[0]
    else:
        who = None
    pmid_fmt = _format_pmid(pmid)
    if who:
        text = f"{who}, {yr}" if yr else who
    else:
        # No author known: fall back to the PMID so the citation still points somewhere checkable
        text = f"{pmid_fmt}, {yr}" if pmid_fmt and yr else (pmid_fmt or (str(yr) if yr else None))
    doi_clean = None
    if doi:
        doi_clean = re.sub(r"^(doi:|https?://(dx\.)?doi\.org/)", "", str(doi).strip(), flags=re.IGNORECASE) or None
    pmid_digits = pmid_fmt.split(":", 1)[1] if pmid_fmt else None
    return {
        "text": text,
        "authors_known": bool(names),
        "doi": doi_clean,
        "doi_url": f"https://doi.org/{doi_clean}" if doi_clean else None,
        "pubmed_url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid_digits}/" if pmid_digits else None,
    }


def pubmed_author_lookup(pmids: list[str], *, timeout: float = 5.0) -> dict[str, list[str]]:
    """Fetch author lists from NCBI E-utilities esummary for bare-digit PMIDs; returns {} for any PMID on error."""
    digits = sorted({p.split(":", 1)[-1].strip() for p in pmids if p and p.split(":", 1)[-1].strip().isdigit()})
    out: dict[str, list[str]] = {}
    for i in range(0, len(digits), 200):
        batch = digits[i:i + 200]
        try:
            resp = requests.get(
                PUBMED_ESUMMARY_URL,
                params={"db": "pubmed", "id": ",".join(batch), "retmode": "json", "tool": "nf1-swarm-oracle"},
                timeout=timeout,
            )
            if resp.status_code != 200:
                continue
            result = resp.json().get("result", {})
        except Exception:
            continue
        for uid in batch:
            rec = result.get(uid)
            if not isinstance(rec, dict):
                continue
            names = [a.get("name") for a in rec.get("authors", []) if isinstance(a, dict) and a.get("name")]
            if names:
                out[uid] = names
    return out


def rank_linked_claims(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order an entity's linked claims by how much they are about it.

    A claim with the entity as its subject comes before one that only mentions it as an object; then a claim
    linked to fewer entities (more specific to this one) comes first; then higher evidence strength; then claim_id.
    Each row needs `link_type`, `n_linked_entities`, `evidence_strength` and `claim_id`."""
    return sorted(
        rows,
        key=lambda r: (
            0 if r.get("link_type") == "HAS_SUBJECT" else 1,
            r.get("n_linked_entities") or 0,
            -(r.get("evidence_strength") or 0),
            r.get("claim_id") or "",
        ),
    )


def _collect_linked_claims(claim_rows: list[dict[str, Any]], as_of_year: int | None) -> list[dict[str, Any]]:
    """Turn raw claim-link rows into one dict per claim, preferring HAS_SUBJECT when a claim links both ways."""
    by_id: dict[str, dict[str, Any]] = {}
    for r in claim_rows:
        cid = r["claim_id"]
        if cid in by_id:
            if r["link_type"] == "HAS_SUBJECT":
                by_id[cid]["link_type"] = "HAS_SUBJECT"
            continue
        year = _parse_year(r.get("source_year")) or _parse_year(r.get("pub_year")) or _parse_year(r.get("source_date"))
        if as_of_year is not None and (year is None or year > as_of_year):
            continue
        by_id[cid] = {
            "claim_id": cid,
            "link_type": r["link_type"],
            "claim_text": r["claim_text"],
            "evidence_strength": r["evidence_strength"],
            "evidence_type": r["evidence_type"],
            "source_pmid": _format_pmid(r.get("pmid")),
            "source_doi": r.get("doi"),
            "source_title": r.get("title"),
            "source_first_author": r.get("first_author"),
            "source_date": r["source_date"],
            "source_year": year,
            "reinforced_by": list(r["reinforced_by"] or []),
            "contradicted_by": list(r["contradicted_by"] or []),
        }
    return list(by_id.values())


def _collapse_gene_orthologs(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fold non-human Gene matches into the human Gene match with the same symbol, keeping the order otherwise.

    A symbol group with no human gene is left as it is: there is nothing to prefer, so every match stays listed."""
    human_by_symbol: dict[str, dict[str, Any]] = {}
    for m in matches:
        if m.get("label") == "Gene" and m.get("taxon") == HUMAN_TAXON:
            human_by_symbol.setdefault((m.get("name") or "").lower(), m)
    out: list[dict[str, Any]] = []
    for m in matches:
        if m.get("label") == "Gene":
            human = human_by_symbol.get((m.get("name") or "").lower())
            if human is not None and human is not m:
                human.setdefault("other_species_curies", []).append(m["curie"])
                continue
        out.append(m)
    return out


def _has_hgnc_column(schema: dict[str, Any], label: str) -> bool:
    """True if `label`'s node schema has an `hgnc_id` column (Gene), which marks a human gene when set."""
    spec = schema.get("node_schemas", {}).get(label, {})
    return "hgnc_id" in list(spec.get("required", [])) + list(spec.get("optional", []))


def _score_entity_match(query_lc: str, expanded_lc: str, curie: str, display: str) -> int:
    """Rank entity match quality (higher is better; 0 means no match)."""
    cid_lc = curie.lower()
    disp_lc = (display or "").lower()
    for term in (query_lc, expanded_lc):
        if not term:
            continue
        if cid_lc == term:
            return 100
        if disp_lc == term:
            return 95
        if disp_lc.startswith(term) or cid_lc.startswith(term):
            return 80
        if term in disp_lc or term in cid_lc:
            return 60
    # Token overlap fallback for multi-word queries
    tokens = [t for t in re.split(r"\s+", expanded_lc) if len(t) >= 2]
    if tokens and all(t in disp_lc or t in cid_lc for t in tokens):
        return 50
    return 0


class GraphBackend(Protocol):
    """Thin read-only backend protocol shared by LadybugDB and Neo4j adapters."""

    backend_name: str

    def resolve_entity(self, query: str, label: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        """Resolve free text or CURIE to ranked `{curie, label, name, match_score, taxon}` dicts.

        `taxon` is `NCBITaxon:9606` for a Gene with an HGNC id (HGNC names human genes only), else None."""
        ...

    def search_claims(
        self,
        query: str,
        entity_curies: list[str] | None = None,
        min_strength: int | None = None,
        as_of_year: int | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search accepted claims with optional entity, evidence-strength, and `as_of_year` filters."""
        ...

    def get_entity_neighborhood(
        self, curie: str, as_of_year: int | None = None, limit: int = 25
    ) -> dict[str, Any]:
        """Return `{found, entity, summary_edges, total_summary_edges, linked_claims}` for one CURIE.

        `linked_claims` holds every linked claim (not capped by `limit`), each with `n_linked_entities`, so the
        service can rank and page them."""
        ...

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        """Return `{claim, publication, linked_entities, claim_links}` for one claim_id, or None if absent."""
        ...

    def get_entity_info(self, curie: str) -> dict[str, Any] | None:
        """Look up `{curie, label, name}` for a single entity CURIE, or None if absent."""
        ...

    def get_bio_adjacency(self) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """Return `(node_info_by_curie, adjacency_lists)` over typed Biolink entity edges for BFS."""
        ...

    def get_counts(self) -> dict[str, Any]:
        """Return live node/edge counts by label/type plus `fts_enabled` status."""
        ...

    def run_cypher_readonly(self, query: str, limit: int = 50) -> dict[str, Any]:
        """Validate and execute a strictly read-only Cypher query, returning `{columns, rows, row_count, truncated}`."""
        ...

    def close(self) -> None:
        """Release underlying database connections/handles."""
        ...


# --------------------------------------------------------------------------------------
# LadybugDB Read-Only Adapter (Default)
# --------------------------------------------------------------------------------------
class LadybugBackend:
    """Read-only LadybugDB adapter over a single .lbug file."""

    backend_name = "ladybug"

    def __init__(self, db_path: Path, schema: dict[str, Any]):
        """Open a `.lbug` database in strict `read_only=True` mode and detect whether FTS is available."""
        try:
            import ladybug as lb
        except ImportError as exc:
            raise RuntimeError(
                "ladybug is not installed. Run with:\n"
                "  uv run --extra ladybug --extra mcp python scripts/mcp_oracle.py"
            ) from exc

        self.db_path = Path(db_path).resolve()
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"LadybugDB file not found: {self.db_path}\n"
                "Build one with: uv run --extra ladybug python scripts/build_ladybug.py --fts"
            )
        self.schema = schema
        self._db = lb.Database(str(self.db_path), read_only=True)
        self._conn = lb.Connection(self._db)
        self._has_fts = self._detect_fts()

    def _detect_fts(self) -> bool:
        """Return True if the LadybugDB FTS extension and `Claim.claim_text_idx` index are usable."""
        try:
            self._conn.execute("LOAD fts")
            self._conn.execute(
                "CALL QUERY_FTS_INDEX('Claim', 'claim_text_idx', 'NF1') RETURN node.claim_id LIMIT 1"
            ).get_all()
            return True
        except Exception:
            return False

    def _rows(self, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a read-only parameterized Cypher query and return rows as `{column: value}` dicts."""
        res = self._conn.execute(query, params or {})
        cols = res.get_column_names()
        return [dict(zip(cols, row)) for row in res.get_all()]

    def _single(self, query: str, params: dict[str, Any] | None = None) -> Any:
        """Execute a read-only Cypher query and return the first column of the first row."""
        res = self._conn.execute(query, params or {})
        return res.get_next()[0]

    def _existing_rel_tables(self) -> set[str]:
        """Return the set of relationship table names currently present in the `.lbug` catalog."""
        return {r["name"] for r in self._rows("CALL show_tables() RETURN name, type") if r["type"] == "REL"}

    def _existing_node_tables(self) -> set[str]:
        """Return the set of node table names currently present in the `.lbug` catalog."""
        return {r["name"] for r in self._rows("CALL show_tables() RETURN name, type") if r["type"] == "NODE"}

    def _display_expr(self, label: str, var: str = "n") -> str:
        """Build a Cypher `coalesce(...)` expression for a label's display-name columns from `node_schemas.yaml`."""
        cols = self.schema["name_cols_by_label"].get(label, ["id"])
        if len(cols) == 1:
            return f"{var}.{cols[0]}"
        return "coalesce(" + ", ".join(f"{var}.{c}" for c in cols) + ")"

    def resolve_entity(self, query: str, label: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        """Match free text, NF1 abbreviations, or CURIEs across entity node tables, ranked by match score."""
        q_clean = query.strip()
        if not q_clean:
            return []
        q_lc = q_clean.lower()
        expanded_lc = ENTITY_SYNONYMS.get(q_lc, q_lc).lower()

        existing_nodes = self._existing_node_tables()
        target_labels = [label] if label else self.schema["entity_labels"]
        target_labels = [lbl for lbl in target_labels if lbl in self.schema["entity_labels"] and lbl in existing_nodes]

        matches: list[tuple[int, dict[str, Any]]] = []
        for lbl in target_labels:
            disp_expr = self._display_expr(lbl, "n")
            hgnc_expr = "n.hgnc_id" if _has_hgnc_column(self.schema, lbl) else "NULL"
            for row in self._rows(f"MATCH (n:{lbl}) RETURN n.id AS id, {disp_expr} AS display_name, {hgnc_expr} AS hgnc"):
                cid = row["id"]
                disp = row["display_name"] or cid
                score = _score_entity_match(q_lc, expanded_lc, cid, disp)
                if score > 0:
                    matches.append((score, {
                        "curie": cid, "label": lbl, "name": disp, "match_score": score,
                        "taxon": HUMAN_TAXON if row["hgnc"] else None,
                    }))

        matches.sort(key=lambda item: (-item[0], len(item[1]["name"]), item[1]["curie"]))
        return [m[1] for m in matches[:limit]]

    def get_entity_info(self, curie: str) -> dict[str, Any] | None:
        """Fetch `{curie, label, name}` for a single entity CURIE across entity tables, or None if absent."""
        existing_nodes = self._existing_node_tables()
        for lbl in self.schema["entity_labels"]:
            if lbl not in existing_nodes:
                continue
            disp_expr = self._display_expr(lbl, "n")
            rows = self._rows(
                f"MATCH (n:{lbl} {{id: $id}}) RETURN n.id AS id, {disp_expr} AS display_name",
                {"id": curie},
            )
            if rows:
                return {"curie": rows[0]["id"], "label": lbl, "name": rows[0]["display_name"] or rows[0]["id"]}
        return None

    def _entity_linked_claim_ids(self, entity_curies: list[str]) -> set[str]:
        """Return Claim IDs linked to ANY of the given entity CURIEs via HAS_SUBJECT or HAS_OBJECT."""
        curie_set = set(entity_curies)
        linked: set[str] = set()
        for r in self._rows(
            "MATCH (c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(e) WHERE e.id IN $ids RETURN DISTINCT c.claim_id AS cid",
            {"ids": sorted(curie_set)},
        ):
            linked.add(r["cid"])
        return linked

    def _claim_pub_map(self, claim_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Map each `claim_id` to its linked Publication's `{pmid, pub_year, doi, title, first_author}` via `EXTRACTED_FROM`."""
        if not claim_ids:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for r in self._rows(
            "MATCH (c:Claim)-[:EXTRACTED_FROM]->(p:Publication) "
            "WHERE c.claim_id IN $ids RETURN c.claim_id AS cid, p.pmid AS pmid, p.year AS pub_year, "
            "p.doi AS doi, p.title AS title, p.first_author AS first_author",
            {"ids": claim_ids},
        ):
            out[r["cid"]] = {k: r[k] for k in ("pmid", "pub_year", "doi", "title", "first_author")}
        return out

    def _linked_entity_counts(self, claim_ids: list[str]) -> dict[str, int]:
        """Count distinct entities each claim links to via HAS_SUBJECT or HAS_OBJECT."""
        if not claim_ids:
            return {}
        return {
            r["cid"]: int(r["n"])
            for r in self._rows(
                "MATCH (c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(e) WHERE c.claim_id IN $ids "
                "RETURN c.claim_id AS cid, count(DISTINCT e.id) AS n",
                {"ids": claim_ids},
            )
        }

    def search_claims(
        self,
        query: str,
        entity_curies: list[str] | None = None,
        min_strength: int | None = None,
        as_of_year: int | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search `Claim` nodes via BM25 FTS (or token fallback) with entity, strength, and `as_of_year` filters."""
        allowed_cids = self._entity_linked_claim_ids(entity_curies) if entity_curies else None
        if allowed_cids is not None and not allowed_cids:
            return []

        q_clean = query.strip()
        candidates: list[dict[str, Any]] = []

        if q_clean and self._has_fts:
            fts_rows = self._rows(
                "CALL QUERY_FTS_INDEX('Claim', 'claim_text_idx', $q) "
                "RETURN node.claim_id AS claim_id, node.claim_text AS claim_text, "
                "node.evidence_strength AS evidence_strength, node.evidence_type AS evidence_type, "
                "node.source_date AS source_date, node.source_year AS source_year, "
                "node.reinforced_by AS reinforced_by, node.contradicted_by AS contradicted_by, "
                "score ORDER BY score DESC LIMIT $k",
                {"q": q_clean, "k": max(limit * 15, 250)},
            )
            for r in fts_rows:
                if allowed_cids is not None and r["claim_id"] not in allowed_cids:
                    continue
                if min_strength is not None and (r["evidence_strength"] or 0) < min_strength:
                    continue
                candidates.append(r)
        else:
            # Fallback substring/token search (or pure entity/strength filter when query is empty)
            tokens = [t.lower() for t in re.split(r"\s+", q_clean) if len(t) >= 2]
            all_rows = self._rows(
                "MATCH (c:Claim) RETURN c.claim_id AS claim_id, c.claim_text AS claim_text, "
                "c.evidence_strength AS evidence_strength, c.evidence_type AS evidence_type, "
                "c.source_date AS source_date, c.source_year AS source_year, "
                "c.reinforced_by AS reinforced_by, c.contradicted_by AS contradicted_by"
            )
            for r in all_rows:
                if allowed_cids is not None and r["claim_id"] not in allowed_cids:
                    continue
                if min_strength is not None and (r["evidence_strength"] or 0) < min_strength:
                    continue
                text_lc = (r["claim_text"] or "").lower()
                if tokens:
                    hits = sum(1 for t in tokens if t in text_lc)
                    if hits == 0:
                        continue
                    r["score"] = float(hits) / len(tokens)
                else:
                    r["score"] = float(r["evidence_strength"] or 0)
                candidates.append(r)
            candidates.sort(key=lambda x: (-x["score"], -(x["evidence_strength"] or 0), x["claim_id"]))

        pub_map = self._claim_pub_map([c["claim_id"] for c in candidates])
        results: list[dict[str, Any]] = []
        for r in candidates:
            pub = pub_map.get(r["claim_id"], {})
            year = _parse_year(r.get("source_year")) or _parse_year(pub.get("pub_year")) or _parse_year(r.get("source_date"))
            if as_of_year is not None and (year is None or year > as_of_year):
                continue
            results.append({
                "claim_id": r["claim_id"],
                "claim_text": r["claim_text"],
                "evidence_strength": r["evidence_strength"],
                "evidence_type": r["evidence_type"],
                "source_pmid": _format_pmid(pub.get("pmid")),
                "source_doi": pub.get("doi"),
                "source_title": pub.get("title"),
                "source_first_author": pub.get("first_author"),
                "source_date": r["source_date"],
                "source_year": year,
                "reinforced_by": list(r["reinforced_by"] or []),
                "contradicted_by": list(r["contradicted_by"] or []),
                "score": round(float(r.get("score", 0.0)), 4),
            })
            if len(results) >= limit:
                break
        return results

    def get_entity_neighborhood(
        self, curie: str, as_of_year: int | None = None, limit: int = 25
    ) -> dict[str, Any]:
        """Return typed Biolink summary edges and linked claims (with optional `as_of_year` cutoff) for `curie`."""
        ent = self.get_entity_info(curie)
        if ent is None:
            return {"found": False, "curie": curie, "summary_edges": [], "linked_claims": []}

        existing_rels = self._existing_rel_tables()
        preds = [p for p in self.schema["bio_predicates"] if p in existing_rels]
        summary_edges: list[dict[str, Any]] = []

        for pred in preds:
            # Outgoing
            for r in self._rows(
                f"MATCH (a {{id: $id}})-[e:{pred}]->(b) "
                f"RETURN label(b) AS olabel, b.id AS oid, e.result_polarity AS polarity, "
                f"e.biolink_predicate AS biolink_predicate, e.claim_ids AS claim_ids, "
                f"e.first_reported AS first_reported, e.approval_date AS approval_date",
                {"id": curie},
            ):
                y = _parse_year(r.get("first_reported")) or _parse_year(r.get("approval_date"))
                if as_of_year is not None and (y is None or y > as_of_year):
                    continue
                other = self.get_entity_info(r["oid"])
                summary_edges.append({
                    "direction": "outgoing",
                    "predicate": pred,
                    "biolink_predicate": r["biolink_predicate"],
                    "result_polarity": r["polarity"] or "positive",
                    "other_curie": r["oid"],
                    "other_label": r["olabel"],
                    "other_name": other["name"] if other else r["oid"],
                    "claim_ids": list(r["claim_ids"] or []),
                    "first_reported": r["first_reported"],
                    "approval_date": r["approval_date"],
                })
            # Incoming
            for r in self._rows(
                f"MATCH (a)-[e:{pred}]->(b {{id: $id}}) "
                f"RETURN label(a) AS slabel, a.id AS sid, e.result_polarity AS polarity, "
                f"e.biolink_predicate AS biolink_predicate, e.claim_ids AS claim_ids, "
                f"e.first_reported AS first_reported, e.approval_date AS approval_date",
                {"id": curie},
            ):
                y = _parse_year(r.get("first_reported")) or _parse_year(r.get("approval_date"))
                if as_of_year is not None and (y is None or y > as_of_year):
                    continue
                other = self.get_entity_info(r["sid"])
                summary_edges.append({
                    "direction": "incoming",
                    "predicate": pred,
                    "biolink_predicate": r["biolink_predicate"],
                    "result_polarity": r["polarity"] or "positive",
                    "other_curie": r["sid"],
                    "other_label": r["slabel"],
                    "other_name": other["name"] if other else r["sid"],
                    "claim_ids": list(r["claim_ids"] or []),
                    "first_reported": r["first_reported"],
                    "approval_date": r["approval_date"],
                })

        summary_edges.sort(key=lambda e: (-len(e["claim_ids"]), e["predicate"], e["other_curie"]))

        # Linked claims via HAS_SUBJECT / HAS_OBJECT + EXTRACTED_FROM
        claim_rows = self._rows(
            "MATCH (c:Claim)-[r:HAS_SUBJECT|HAS_OBJECT]->(e {id: $id}), (c)-[:EXTRACTED_FROM]->(p:Publication) "
            "RETURN c.claim_id AS claim_id, label(r) AS link_type, c.claim_text AS claim_text, "
            "c.evidence_strength AS evidence_strength, c.evidence_type AS evidence_type, "
            "c.source_date AS source_date, c.source_year AS source_year, "
            "c.reinforced_by AS reinforced_by, c.contradicted_by AS contradicted_by, "
            "p.pmid AS pmid, p.year AS pub_year, p.doi AS doi, p.title AS title, p.first_author AS first_author",
            {"id": curie},
        )
        linked_claims = _collect_linked_claims(claim_rows, as_of_year)
        counts = self._linked_entity_counts([c["claim_id"] for c in linked_claims])
        for c in linked_claims:
            c["n_linked_entities"] = counts.get(c["claim_id"], 0)

        return {
            "found": True,
            "entity": ent,
            "summary_edges": summary_edges[:limit],
            "total_summary_edges": len(summary_edges),
            "linked_claims": linked_claims,
        }

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        """Fetch one Claim node's properties, its Publication, linked entities, and SUPPORTS/CONTRADICTS links."""
        rows = self._rows("MATCH (c:Claim {claim_id: $id}) RETURN c", {"id": claim_id})
        if not rows:
            return None
        claim = {k: v for k, v in rows[0]["c"].items() if not k.startswith("_")}
        pub = self._claim_pub_map([claim_id]).get(claim_id)
        rels = self._existing_rel_tables()
        link_rels = "|".join(r for r in ("HAS_SUBJECT", "HAS_OBJECT", "VALIDATED_IN") if r in rels)
        linked: list[dict[str, Any]] = []
        for r in self._rows(
            f"MATCH (c:Claim {{claim_id: $id}})-[r:{link_rels}]->(e) "
            "RETURN label(r) AS link_type, e.id AS curie ORDER BY link_type, curie",
            {"id": claim_id},
        ) if link_rels else []:
            info = self.get_entity_info(r["curie"]) or {"curie": r["curie"], "label": None, "name": r["curie"]}
            linked.append({"link_type": r["link_type"], **info})
        claim_links: list[dict[str, Any]] = []
        for rel in ("SUPPORTS", "CONTRADICTS"):
            if rel not in rels:
                continue
            for r in self._rows(
                f"MATCH (c:Claim {{claim_id: $id}})-[:{rel}]->(o:Claim) RETURN o.claim_id AS other",
                {"id": claim_id},
            ):
                claim_links.append({"relation": rel, "direction": "outgoing", "claim_id": r["other"]})
            for r in self._rows(
                f"MATCH (o:Claim)-[:{rel}]->(c:Claim {{claim_id: $id}}) RETURN o.claim_id AS other",
                {"id": claim_id},
            ):
                claim_links.append({"relation": rel, "direction": "incoming", "claim_id": r["other"]})
        return {"claim": claim, "publication": pub, "linked_entities": linked, "claim_links": claim_links}

    def get_bio_adjacency(self) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """Load all entity display metadata and undirected adjacency lists over typed Biolink edges for BFS pathfinding."""
        existing_nodes = self._existing_node_tables()
        existing_rels = self._existing_rel_tables()
        node_info: dict[str, dict[str, Any]] = {}
        for lbl in self.schema["entity_labels"]:
            if lbl not in existing_nodes:
                continue
            disp_expr = self._display_expr(lbl, "n")
            for r in self._rows(f"MATCH (n:{lbl}) RETURN n.id AS id, {disp_expr} AS name"):
                node_info[r["id"]] = {"curie": r["id"], "label": lbl, "name": r["name"] or r["id"]}

        adj: dict[str, list[dict[str, Any]]] = {}
        for pred in self.schema["bio_predicates"]:
            if pred not in existing_rels:
                continue
            for r in self._rows(
                f"MATCH (a)-[e:{pred}]->(b) "
                f"RETURN a.id AS sid, b.id AS oid, e.result_polarity AS polarity, "
                f"e.claim_ids AS claim_ids, e.first_reported AS first_reported"
            ):
                s, o = r["sid"], r["oid"]
                cids = list(r["claim_ids"] or [])
                pol = r["polarity"] or "positive"
                adj.setdefault(s, []).append({
                    "from": s, "to": o, "predicate": pred, "direction": "outgoing",
                    "result_polarity": pol, "claim_ids": cids, "first_reported": r["first_reported"],
                })
                adj.setdefault(o, []).append({
                    "from": o, "to": s, "predicate": pred, "direction": "incoming",
                    "result_polarity": pol, "claim_ids": cids, "first_reported": r["first_reported"],
                })
        return node_info, adj

    def get_counts(self) -> dict[str, Any]:
        """Count nodes per governance label and edges per relationship type in the active `.lbug` database."""
        existing_nodes = self._existing_node_tables()
        existing_rels = self._existing_rel_tables()
        nodes_by_label: dict[str, int] = {}
        for lbl in self.schema["all_node_labels"]:
            if lbl in existing_nodes:
                n = int(self._single(f"MATCH (n:{lbl}) RETURN count(n)"))
                if n:
                    nodes_by_label[lbl] = n
        edges_by_type: dict[str, int] = {}
        for pred in sorted(set(self.schema["edge_types"]) | {"ASSOCIATED_WITH"}):
            if pred in existing_rels:
                n = int(self._single(f"MATCH ()-[r:{pred}]->() RETURN count(r)"))
                if n:
                    edges_by_type[pred] = n
        return {
            "nodes_by_label": nodes_by_label,
            "edges_by_type": edges_by_type,
            "total_nodes": sum(nodes_by_label.values()),
            "total_edges": sum(edges_by_type.values()),
            "fts_enabled": self._has_fts,
        }

    def run_cypher_readonly(self, query: str, limit: int = 50) -> dict[str, Any]:
        """Validate `query` with `validate_readonly_cypher()` and execute it on the `read_only=True` connection."""
        q = validate_readonly_cypher(query)
        res = self._conn.execute(q)
        cols = res.get_column_names()
        rows_raw = res.get_all()
        truncated = len(rows_raw) > limit
        rows = [dict(zip(cols, r)) for r in rows_raw[:limit]]
        return {"columns": cols, "rows": rows, "row_count": len(rows), "truncated": truncated}

    def close(self) -> None:
        """Close the LadybugDB connection and database handle."""
        self._conn.close()
        self._db.close()


# --------------------------------------------------------------------------------------
# Neo4j Read-Only Adapter (Optional)
# --------------------------------------------------------------------------------------
class Neo4jBackend:
    """Optional read-only Neo4j adapter using execute_read() transactions only."""

    backend_name = "neo4j"

    def __init__(self, schema: dict[str, Any], driver: Any | None = None):
        """Connect to Neo4j using env-only `NEO4J_URI` and `NEO4J_PASSWORD` (or an injected test driver)."""
        self.schema = schema
        if driver is not None:
            self._driver = driver
            self._owns_driver = False
            return

        from neo4j import GraphDatabase

        uri = os.environ.get("NEO4J_URI")
        pw = os.environ.get("NEO4J_PASSWORD")
        if not uri or not pw:
            raise RuntimeError(
                "NEO4J_URI and NEO4J_PASSWORD must both be set in the environment for --backend neo4j. "
                "There is no default."
            )
        self._driver = GraphDatabase.driver(uri, auth=("neo4j", pw))
        self._driver.verify_connectivity()
        self._owns_driver = True

    def _read(self, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a Cypher query inside a Neo4j read-only `execute_read()` transaction."""
        with self._driver.session() as session:
            return session.execute_read(lambda tx: tx.run(query, **(params or {})).data())

    def resolve_entity(self, query: str, label: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        """Resolve free text, NF1 abbreviations, or CURIEs against Neo4j entity nodes via `execute_read()`."""
        q_clean = query.strip()
        if not q_clean:
            return []
        q_lc = q_clean.lower()
        expanded_lc = ENTITY_SYNONYMS.get(q_lc, q_lc).lower()
        target_labels = [label] if (label and label in self.schema["entity_labels"]) else self.schema["entity_labels"]

        rows = self._read(
            "MATCH (n) WHERE n.id IS NOT NULL AND labels(n)[0] IN $labels "
            "RETURN n.id AS id, labels(n)[0] AS label, n.hgnc_id AS hgnc, "
            "coalesce(n.name, n.symbol, n.title, n.hgvs_protein, n.nct_id, n.id) AS display_name",
            {"labels": target_labels},
        )
        matches = []
        for r in rows:
            score = _score_entity_match(q_lc, expanded_lc, r["id"], r["display_name"] or r["id"])
            if score > 0:
                matches.append((score, {
                    "curie": r["id"], "label": r["label"], "name": r["display_name"] or r["id"], "match_score": score,
                    "taxon": HUMAN_TAXON if r.get("hgnc") else None,
                }))
        matches.sort(key=lambda item: (-item[0], len(item[1]["name"]), item[1]["curie"]))
        return [m[1] for m in matches[:limit]]

    def get_entity_info(self, curie: str) -> dict[str, Any] | None:
        """Fetch `{curie, label, name}` for a single entity CURIE in Neo4j, or None if absent."""
        rows = self._read(
            "MATCH (n {id: $id}) WHERE labels(n)[0] IN $labels "
            "RETURN n.id AS id, labels(n)[0] AS label, "
            "coalesce(n.name, n.symbol, n.title, n.hgvs_protein, n.nct_id, n.id) AS name LIMIT 1",
            {"id": curie, "labels": self.schema["entity_labels"]},
        )
        if not rows:
            return None
        r = rows[0]
        return {"curie": r["id"], "label": r["label"], "name": r["name"] or r["id"]}

    def search_claims(
        self,
        query: str,
        entity_curies: list[str] | None = None,
        min_strength: int | None = None,
        as_of_year: int | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search Neo4j `Claim` nodes via read-only transaction with token scoring and optional filters."""
        if entity_curies:
            rows = self._read(
                "MATCH (c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(e) WHERE e.id IN $ids "
                "WITH DISTINCT c "
                "OPTIONAL MATCH (c)-[:EXTRACTED_FROM]->(p:Publication) "
                "RETURN c.claim_id AS claim_id, c.claim_text AS claim_text, "
                "c.evidence_strength AS evidence_strength, c.evidence_type AS evidence_type, "
                "c.source_date AS source_date, c.source_year AS source_year, "
                "c.reinforced_by AS reinforced_by, c.contradicted_by AS contradicted_by, "
                "p.pmid AS pmid, p.year AS pub_year, p.doi AS doi, p.title AS title, p.first_author AS first_author",
                {"ids": entity_curies},
            )
        else:
            rows = self._read(
                "MATCH (c:Claim) OPTIONAL MATCH (c)-[:EXTRACTED_FROM]->(p:Publication) "
                "RETURN c.claim_id AS claim_id, c.claim_text AS claim_text, "
                "c.evidence_strength AS evidence_strength, c.evidence_type AS evidence_type, "
                "c.source_date AS source_date, c.source_year AS source_year, "
                "c.reinforced_by AS reinforced_by, c.contradicted_by AS contradicted_by, "
                "p.pmid AS pmid, p.year AS pub_year, p.doi AS doi, p.title AS title, p.first_author AS first_author"
            )
        tokens = [t.lower() for t in re.split(r"\s+", query.strip()) if len(t) >= 2]
        scored = []
        for r in rows:
            if min_strength is not None and (r["evidence_strength"] or 0) < min_strength:
                continue
            year = _parse_year(r.get("source_year")) or _parse_year(r.get("pub_year")) or _parse_year(r.get("source_date"))
            if as_of_year is not None and (year is None or year > as_of_year):
                continue
            text_lc = (r["claim_text"] or "").lower()
            if tokens:
                hits = sum(1 for t in tokens if t in text_lc)
                if hits == 0:
                    continue
                score = float(hits) / len(tokens)
            else:
                score = float(r["evidence_strength"] or 0)
            scored.append({
                "claim_id": r["claim_id"],
                "claim_text": r["claim_text"],
                "evidence_strength": r["evidence_strength"],
                "evidence_type": r["evidence_type"],
                "source_pmid": _format_pmid(r["pmid"]),
                "source_doi": r.get("doi"),
                "source_title": r.get("title"),
                "source_first_author": r.get("first_author"),
                "source_date": r["source_date"],
                "source_year": year,
                "reinforced_by": list(r["reinforced_by"] or []),
                "contradicted_by": list(r["contradicted_by"] or []),
                "score": round(score, 4),
            })
        scored.sort(key=lambda x: (-x["score"], -(x["evidence_strength"] or 0), x["claim_id"]))
        return scored[:limit]

    def get_entity_neighborhood(
        self, curie: str, as_of_year: int | None = None, limit: int = 25
    ) -> dict[str, Any]:
        """Return typed Biolink summary edges and linked claims (with optional `as_of_year` cutoff) from Neo4j."""
        ent = self.get_entity_info(curie)
        if ent is None:
            return {"found": False, "curie": curie, "summary_edges": [], "linked_claims": []}

        preds = self.schema["bio_predicates"]
        out_rows = self._read(
            "MATCH (a {id: $id})-[e]->(b) WHERE type(e) IN $preds "
            "RETURN 'outgoing' AS direction, type(e) AS predicate, e.biolink_predicate AS biolink_predicate, "
            "e.result_polarity AS polarity, b.id AS other_curie, labels(b)[0] AS other_label, "
            "coalesce(b.name, b.symbol, b.title, b.id) AS other_name, "
            "e.claim_ids AS claim_ids, e.first_reported AS first_reported, e.approval_date AS approval_date",
            {"id": curie, "preds": preds},
        )
        in_rows = self._read(
            "MATCH (a)-[e]->(b {id: $id}) WHERE type(e) IN $preds "
            "RETURN 'incoming' AS direction, type(e) AS predicate, e.biolink_predicate AS biolink_predicate, "
            "e.result_polarity AS polarity, a.id AS other_curie, labels(a)[0] AS other_label, "
            "coalesce(a.name, a.symbol, a.title, a.id) AS other_name, "
            "e.claim_ids AS claim_ids, e.first_reported AS first_reported, e.approval_date AS approval_date",
            {"id": curie, "preds": preds},
        )
        summary_edges = []
        for r in out_rows + in_rows:
            y = _parse_year(r.get("first_reported")) or _parse_year(r.get("approval_date"))
            if as_of_year is not None and (y is None or y > as_of_year):
                continue
            summary_edges.append({
                "direction": r["direction"],
                "predicate": r["predicate"],
                "biolink_predicate": r["biolink_predicate"],
                "result_polarity": r["polarity"] or "positive",
                "other_curie": r["other_curie"],
                "other_label": r["other_label"],
                "other_name": r["other_name"] or r["other_curie"],
                "claim_ids": list(r["claim_ids"] or []),
                "first_reported": r["first_reported"],
                "approval_date": r["approval_date"],
            })
        summary_edges.sort(key=lambda e: (-len(e["claim_ids"]), e["predicate"], e["other_curie"]))

        claim_rows = self._read(
            "MATCH (c:Claim)-[r:HAS_SUBJECT|HAS_OBJECT]->(e {id: $id}), (c)-[:EXTRACTED_FROM]->(p:Publication) "
            "RETURN c.claim_id AS claim_id, type(r) AS link_type, c.claim_text AS claim_text, "
            "c.evidence_strength AS evidence_strength, c.evidence_type AS evidence_type, "
            "c.source_date AS source_date, c.source_year AS source_year, "
            "c.reinforced_by AS reinforced_by, c.contradicted_by AS contradicted_by, "
            "p.pmid AS pmid, p.year AS pub_year, p.doi AS doi, p.title AS title, p.first_author AS first_author",
            {"id": curie},
        )
        linked_claims = _collect_linked_claims(claim_rows, as_of_year)
        if linked_claims:
            counts = {
                r["cid"]: int(r["n"])
                for r in self._read(
                    "MATCH (c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(e) WHERE c.claim_id IN $ids "
                    "RETURN c.claim_id AS cid, count(DISTINCT e.id) AS n",
                    {"ids": [c["claim_id"] for c in linked_claims]},
                )
            }
            for c in linked_claims:
                c["n_linked_entities"] = counts.get(c["claim_id"], 0)

        return {
            "found": True,
            "entity": ent,
            "summary_edges": summary_edges[:limit],
            "total_summary_edges": len(summary_edges),
            "linked_claims": linked_claims,
        }

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        """Fetch one Claim's properties, its Publication, linked entities, and SUPPORTS/CONTRADICTS links from Neo4j."""
        rows = self._read("MATCH (c:Claim {claim_id: $id}) RETURN properties(c) AS c", {"id": claim_id})
        if not rows:
            return None
        pub_rows = self._read(
            "MATCH (c:Claim {claim_id: $id})-[:EXTRACTED_FROM]->(p:Publication) "
            "RETURN p.pmid AS pmid, p.year AS pub_year, p.doi AS doi, p.title AS title, p.first_author AS first_author LIMIT 1",
            {"id": claim_id},
        )
        linked_rows = self._read(
            "MATCH (c:Claim {claim_id: $id})-[r]->(e) WHERE type(r) IN ['HAS_SUBJECT', 'HAS_OBJECT', 'VALIDATED_IN'] "
            "RETURN type(r) AS link_type, e.id AS curie, labels(e)[0] AS label, "
            "coalesce(e.name, e.symbol, e.title, e.hgvs_protein, e.nct_id, e.id) AS name ORDER BY link_type, curie",
            {"id": claim_id},
        )
        link_rows = self._read(
            "MATCH (c:Claim {claim_id: $id})-[r]-(o:Claim) WHERE type(r) IN ['SUPPORTS', 'CONTRADICTS'] "
            "RETURN type(r) AS relation, CASE WHEN startNode(r) = c THEN 'outgoing' ELSE 'incoming' END AS direction, "
            "o.claim_id AS claim_id ORDER BY relation, claim_id",
            {"id": claim_id},
        )
        return {
            "claim": rows[0]["c"],
            "publication": pub_rows[0] if pub_rows else None,
            "linked_entities": [
                {"link_type": r["link_type"], "curie": r["curie"], "label": r["label"], "name": r["name"] or r["curie"]}
                for r in linked_rows
            ],
            "claim_links": link_rows,
        }

    def get_bio_adjacency(self) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """Load Neo4j entity metadata and Biolink edge adjacency lists for bounded BFS pathfinding."""
        node_rows = self._read(
            "MATCH (n) WHERE n.id IS NOT NULL AND labels(n)[0] IN $labels "
            "RETURN n.id AS id, labels(n)[0] AS label, coalesce(n.name, n.symbol, n.title, n.id) AS name",
            {"labels": self.schema["entity_labels"]},
        )
        node_info = {r["id"]: {"curie": r["id"], "label": r["label"], "name": r["name"] or r["id"]} for r in node_rows}
        edge_rows = self._read(
            "MATCH (a)-[e]->(b) WHERE type(e) IN $preds "
            "RETURN a.id AS sid, type(e) AS pred, b.id AS oid, e.result_polarity AS polarity, "
            "e.claim_ids AS claim_ids, e.first_reported AS first_reported",
            {"preds": self.schema["bio_predicates"]},
        )
        adj: dict[str, list[dict[str, Any]]] = {}
        for r in edge_rows:
            s, o = r["sid"], r["oid"]
            cids = list(r["claim_ids"] or [])
            pol = r["polarity"] or "positive"
            adj.setdefault(s, []).append({
                "from": s, "to": o, "predicate": r["pred"], "direction": "outgoing",
                "result_polarity": pol, "claim_ids": cids, "first_reported": r["first_reported"],
            })
            adj.setdefault(o, []).append({
                "from": o, "to": s, "predicate": r["pred"], "direction": "incoming",
                "result_polarity": pol, "claim_ids": cids, "first_reported": r["first_reported"],
            })
        return node_info, adj

    def get_counts(self) -> dict[str, Any]:
        """Count Neo4j nodes by label (excluding `Counter`) and relationships by type via `execute_read()`."""
        n_rows = self._read("MATCH (n) WHERE NOT n:Counter RETURN labels(n)[0] AS k, count(*) AS n ORDER BY k")
        e_rows = self._read("MATCH ()-[r]->() RETURN type(r) AS k, count(*) AS n ORDER BY k")
        nodes_by_label = {r["k"]: int(r["n"]) for r in n_rows}
        edges_by_type = {r["k"]: int(r["n"]) for r in e_rows}
        return {
            "nodes_by_label": nodes_by_label,
            "edges_by_type": edges_by_type,
            "total_nodes": sum(nodes_by_label.values()),
            "total_edges": sum(edges_by_type.values()),
            "fts_enabled": False,
        }

    def run_cypher_readonly(self, query: str, limit: int = 50) -> dict[str, Any]:
        """Validate `query` with `validate_readonly_cypher()` and execute inside a Neo4j `execute_read()` transaction."""
        q = validate_readonly_cypher(query)
        rows_raw = self._read(q)
        truncated = len(rows_raw) > limit
        rows = rows_raw[:limit]
        cols = list(rows[0].keys()) if rows else []
        return {"columns": cols, "rows": rows, "row_count": len(rows), "truncated": truncated}

    def close(self) -> None:
        """Close the Neo4j driver if this adapter owns it."""
        if self._owns_driver:
            self._driver.close()


# --------------------------------------------------------------------------------------
# Shared Oracle Service (Pure JSON Tools)
# --------------------------------------------------------------------------------------
class NF1OracleService:
    """Backend-agnostic read-only NF1 knowledge graph oracle returning deterministic JSON dicts."""

    def __init__(
        self,
        backend: GraphBackend,
        schema: dict[str, Any],
        claims_dir: Path | None = DEFAULT_CLAIMS_DIR,
    ):
        """Initialize the oracle service with a read-only `GraphBackend`, governance schema, and optional claims dir."""
        self.backend = backend
        self.schema = schema
        self.claims_dir = Path(claims_dir) if claims_dir and Path(claims_dir).is_dir() else None
        # PMID digits -> author list from PubMed (an empty list records a lookup that found none)
        self._author_cache: dict[str, list[str]] = {}

    def _attach_citations(self, rows: list[dict[str, Any]], allow_online_lookup: bool) -> None:
        """Give each claim row a `citation` {text, doi, doi_url, pubmed_url} in author-year form.

        Authors come from the graph's Publication.first_author when set, else from PubMed esummary (cached, and only
        when `allow_online_lookup`). With no author the citation text falls back to 'PMID:<n>, <year>'."""
        def digits(pmid: Any) -> str | None:
            p = _format_pmid(pmid)
            return p.split(":", 1)[1] if p else None

        need = sorted({
            d for r in rows
            if not r.get("source_first_author") and (d := digits(r.get("source_pmid"))) and d not in self._author_cache
        })
        if need and allow_online_lookup:
            found = pubmed_author_lookup(need)
            for d in need:
                # Cache misses too, so one unreachable PMID is not re-fetched on every call
                self._author_cache[d] = found.get(d, [])
        for r in rows:
            first = r.get("source_first_author")
            authors = [first] if first else self._author_cache.get(digits(r.get("source_pmid")) or "", [])
            r["citation"] = format_citation(authors, r.get("source_year"), r.get("source_doi"), r.get("source_pmid"))

    def resolve_entity(
        self,
        query: str,
        label: str | None = None,
        limit: int = 10,
        allow_online_lookup: bool = True,
        collapse_orthologs: bool = True,
    ) -> dict[str, Any]:
        """Resolve `query` to canonical entity CURIEs locally, with optional SRI Name Resolver synonym fallback.

        With `collapse_orthologs`, Gene matches that share a symbol with a human gene (one with an HGNC id) are folded
        into that human match's `other_species_curies` instead of being listed as equal matches."""
        lim = max(1, min(int(limit), 50))
        if label is not None and label not in self.schema["entity_labels"]:
            return {
                "query": query,
                "label": label,
                "error": f"Unknown entity label {label!r}. Allowed: {self.schema['entity_labels']}",
                "matches": [],
            }
        # Fetch extra so collapsing orthologs still leaves `lim` distinct matches
        matches = self.backend.resolve_entity(query=query, label=label, limit=lim * 4 if collapse_orthologs else lim)
        if collapse_orthologs:
            matches = _collapse_gene_orthologs(matches)
        matches = matches[:lim]
        if allow_online_lookup and len(matches) < lim and query.strip():
            seen_curies = {m["curie"] for m in matches}
            for cand_curie in sri_name_lookup(query.strip(), limit=10):
                if cand_curie in seen_curies:
                    continue
                info = self.backend.get_entity_info(cand_curie)
                if info is None:
                    continue
                if label is not None and info["label"] != label:
                    continue
                seen_curies.add(cand_curie)
                matches.append({
                    "curie": info["curie"],
                    "label": info["label"],
                    "name": info["name"],
                    "match_score": 75,
                    "resolved_via": "sri_name_resolver",
                })
                if len(matches) >= lim:
                    break
        return {"query": query, "label": label, "count": len(matches), "matches": matches}

    def search_claims(
        self,
        query: str,
        entity_curies: list[str] | None = None,
        min_strength: int | None = None,
        as_of_year: int | None = None,
        limit: int = 20,
        expand_synonyms: bool = True,
        allow_online_lookup: bool = True,
    ) -> dict[str, Any]:
        """Search accepted claims, enriching each match with its verbatim `source_quote` and an author-year citation.

        The query also runs with each equivalent term from `CLAIM_QUERY_SYNONYMS` substituted in, merged by claim_id
        (best score kept); `queries_run` lists them. When filters are set, `matches_without_filters` reports how many
        claims match the text alone (capped at `limit`), so a filter that removes every match is visible."""
        lim = max(1, min(int(limit), 100))
        variants = expand_claim_query(query) if expand_synonyms else [query.strip()]
        if not variants:
            variants = [query]

        def run(strength: int | None, year: int | None, curies: list[str] | None) -> list[dict[str, Any]]:
            merged: dict[str, dict[str, Any]] = {}
            for v in variants:
                for r in self.backend.search_claims(
                    query=v, entity_curies=curies, min_strength=strength, as_of_year=year, limit=lim,
                ):
                    prev = merged.get(r["claim_id"])
                    if prev is None or r["score"] > prev["score"]:
                        r["matched_query"] = v
                        merged[r["claim_id"]] = r
            return sorted(
                merged.values(), key=lambda x: (-x["score"], -(x["evidence_strength"] or 0), x["claim_id"])
            )[:lim]

        rows = run(min_strength, as_of_year, entity_curies)
        filtered = min_strength is not None or as_of_year is not None or bool(entity_curies)
        unfiltered_n = len(run(None, None, None)) if filtered and query.strip() else None
        for r in rows:
            r["source_quote"] = _load_source_quote(self.claims_dir, r["claim_id"])
        self._attach_citations(rows, allow_online_lookup)
        out: dict[str, Any] = {
            "query": query,
            "queries_run": variants,
            "filters": {
                "entity_curies": entity_curies,
                "min_strength": min_strength,
                "as_of_year": as_of_year,
            },
            "count": len(rows),
            "claims": rows,
        }
        if unfiltered_n is not None:
            out["matches_without_filters"] = unfiltered_n
            if unfiltered_n > len(rows):
                out["note"] = (
                    f"The filters removed matches: {unfiltered_n} claims match the text alone (capped at limit), "
                    f"{len(rows)} pass the filters. Relax min_strength, as_of_year or entity_curies to see them."
                )
        return out

    def get_entity_neighborhood(
        self,
        curie: str,
        as_of_year: int | None = None,
        limit: int = 25,
        offset: int = 0,
        allow_online_lookup: bool = True,
    ) -> dict[str, Any]:
        """Return typed Biolink summary edges and one page of ranked, quote- and citation-enriched linked claims.

        Linked claims are ordered by `rank_linked_claims` (subject before object, then claims linked to fewer
        entities, then evidence strength). `offset` pages through them; `next_offset` is None on the last page."""
        lim = max(1, min(int(limit), 100))
        off = max(0, int(offset))
        res = self.backend.get_entity_neighborhood(curie=curie, as_of_year=as_of_year, limit=lim)
        ranked = rank_linked_claims(res.get("linked_claims", []))
        page = ranked[off:off + lim]
        for c in page:
            c["source_quote"] = _load_source_quote(self.claims_dir, c["claim_id"])
        self._attach_citations(page, allow_online_lookup)
        res["linked_claims"] = page
        res["total_linked_claims"] = len(ranked)
        res["offset"] = off
        res["next_offset"] = off + lim if off + lim < len(ranked) else None
        res["as_of_year"] = as_of_year
        return res

    def get_claim(self, claim_id: str, allow_online_lookup: bool = True) -> dict[str, Any]:
        """Return one claim in full for verification: graph properties, source_quote, publication, citation, links."""
        cid = (claim_id or "").strip()
        rec = self.backend.get_claim(cid) if cid else None
        if rec is None:
            return {"found": False, "claim_id": claim_id}
        claim = rec["claim"]
        pub = rec.get("publication") or {}
        row = {
            "source_pmid": _format_pmid(pub.get("pmid")),
            "source_doi": pub.get("doi"),
            "source_first_author": pub.get("first_author"),
            "source_year": _parse_year(claim.get("source_year")) or _parse_year(pub.get("pub_year"))
            or _parse_year(claim.get("source_date")),
        }
        self._attach_citations([row], allow_online_lookup)
        return {
            "found": True,
            "claim_id": cid,
            "claim": claim,
            "source_quote": _load_source_quote(self.claims_dir, cid),
            "publication": {
                "pmid": row["source_pmid"],
                "doi": row["citation"]["doi"],
                "title": pub.get("title"),
                "year": row["source_year"],
            } if pub else None,
            "citation": row["citation"],
            "linked_entities": rec.get("linked_entities", []),
            "claim_links": rec.get("claim_links", []),
        }

    def find_paths(
        self,
        source_curie: str,
        target_curie: str,
        max_hops: int = 3,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Run bounded simple-path BFS (`max_hops` clamped to 1..4) over Biolink edges, returning hop-level `claim_ids`."""
        hops = max(1, min(int(max_hops), 4))
        lim = max(1, min(int(limit), 50))
        if source_curie == target_curie:
            return {
                "source_curie": source_curie,
                "target_curie": target_curie,
                "max_hops": hops,
                "count": 0,
                "paths": [],
            }

        node_info, adj = self.backend.get_bio_adjacency()
        if source_curie not in node_info or target_curie not in node_info:
            return {
                "source_curie": source_curie,
                "target_curie": target_curie,
                "max_hops": hops,
                "count": 0,
                "paths": [],
                "missing": [c for c in (source_curie, target_curie) if c not in node_info],
            }

        found_paths: list[dict[str, Any]] = []
        queue: deque[tuple[str, list[str], list[dict[str, Any]]]] = deque([(source_curie, [source_curie], [])])

        while queue and len(found_paths) < lim:
            curr, visited, edge_seq = queue.popleft()
            if len(edge_seq) >= hops:
                continue
            # Prefer higher-support edges first for deterministic, informative paths
            neighbors = sorted(
                adj.get(curr, []),
                key=lambda e: (-len(e["claim_ids"]), e["predicate"], e["to"]),
            )
            for edge in neighbors:
                nxt = edge["to"]
                if nxt in visited:
                    continue
                step = {
                    "from_curie": edge["from"],
                    "from_name": node_info.get(edge["from"], {}).get("name", edge["from"]),
                    "predicate": edge["predicate"],
                    "direction": edge["direction"],
                    "result_polarity": edge["result_polarity"],
                    "to_curie": nxt,
                    "to_name": node_info.get(nxt, {}).get("name", nxt),
                    "claim_ids": edge["claim_ids"],
                    "first_reported": edge["first_reported"],
                }
                new_edges = [*edge_seq, step]
                new_visited = [*visited, nxt]
                if nxt == target_curie:
                    found_paths.append({"hops": len(new_edges), "nodes": new_visited, "steps": new_edges})
                    if len(found_paths) >= lim:
                        break
                elif len(new_edges) < hops:
                    queue.append((nxt, new_visited, new_edges))

        return {
            "source_curie": source_curie,
            "target_curie": target_curie,
            "max_hops": hops,
            "count": len(found_paths),
            "paths": found_paths,
        }

    def get_schema(self) -> dict[str, Any]:
        """Return governance node labels, Biolink edge definitions, `Claim` properties, and live graph counts."""
        counts = self.backend.get_counts()
        return {
            "backend": self.backend.backend_name,
            "node_labels": self.schema["all_node_labels"],
            "entity_labels": self.schema["entity_labels"],
            "bio_predicates": self.schema["bio_predicates"],
            "edge_types": {
                pred: {
                    "from": spec.get("from", []),
                    "to": spec.get("to", []),
                    "biolink_predicate": spec.get("biolink_predicate"),
                }
                for pred, spec in self.schema["edge_types"].items()
            },
            "claim_properties": self.schema["claim_properties"],
            "live_counts": counts,
        }

    def run_cypher_readonly(self, query: str, limit: int = 50) -> dict[str, Any]:
        """Run a validated read-only Cypher query with `limit` clamped to `1..200`."""
        lim = max(1, min(int(limit), 200))
        return self.backend.run_cypher_readonly(query=query, limit=lim)


# --------------------------------------------------------------------------------------
# FastMCP Server Registration
# --------------------------------------------------------------------------------------
def create_mcp_server(service: NF1OracleService):
    """Build and return a FastMCP server exposing all 7 read-only NF1 oracle tools."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "mcp is not installed. Run with:\n"
            "  uv run --extra ladybug --extra mcp python scripts/mcp_oracle.py"
        ) from exc

    mcp = FastMCP("nf1-swarm-oracle")

    @mcp.tool()
    def resolve_entity(
        query: str,
        label: str | None = None,
        limit: int = 10,
        allow_online_lookup: bool = True,
        collapse_orthologs: bool = True,
    ) -> dict[str, Any]:
        """Resolve a free-text name, brand/code synonym (e.g. 'Koselugo', 'AZD6244', 'pNF'), or CURIE to canonical graph entities.

        Gene matches carry `taxon` (NCBITaxon:9606 for human genes). By default, other species' genes with the same
        symbol are folded into the human match's `other_species_curies`; pass collapse_orthologs=false to list them."""
        return service.resolve_entity(
            query=query,
            label=label,
            limit=limit,
            allow_online_lookup=allow_online_lookup,
            collapse_orthologs=collapse_orthologs,
        )

    @mcp.tool()
    def search_claims(
        query: str,
        entity_curies: list[str] | None = None,
        min_strength: int | None = None,
        as_of_year: int | None = None,
        limit: int = 20,
        expand_synonyms: bool = True,
        allow_online_lookup: bool = True,
    ) -> dict[str, Any]:
        """Search accepted NF1 claims via BM25 full-text search with optional entity CURIE, min evidence_strength (1-5), and as_of_year filters.

        The query also runs with equivalent terms substituted (e.g. MPNST / malignant peripheral nerve sheath tumor);
        `queries_run` lists them. With filters set, `matches_without_filters` and `note` show when filters removed
        matches. Each claim has a `citation` (author-year text, DOI link, PubMed link; authors fetched from PubMed
        when allow_online_lookup)."""
        return service.search_claims(
            query=query,
            entity_curies=entity_curies,
            min_strength=min_strength,
            as_of_year=as_of_year,
            limit=limit,
            expand_synonyms=expand_synonyms,
            allow_online_lookup=allow_online_lookup,
        )

    @mcp.tool()
    def get_entity_neighborhood(
        curie: str,
        as_of_year: int | None = None,
        limit: int = 25,
        offset: int = 0,
        allow_online_lookup: bool = True,
    ) -> dict[str, Any]:
        """Return typed Biolink summary edges and one page of linked claims with provenance for a canonical entity CURIE.

        Linked claims are ranked by how much they are about the entity (subject before object, then claims linked to
        fewer entities, then evidence strength). Page with `offset`; `total_linked_claims` and `next_offset` say
        what remains. Each claim has an author-year `citation` with DOI and PubMed links."""
        return service.get_entity_neighborhood(
            curie=curie, as_of_year=as_of_year, limit=limit, offset=offset, allow_online_lookup=allow_online_lookup,
        )

    @mcp.tool()
    def get_claim(claim_id: str, allow_online_lookup: bool = True) -> dict[str, Any]:
        """Fetch one claim by claim_id (e.g. 'C0713') to verify a citation: every graph property, the verbatim
        source_quote, the publication, an author-year citation with DOI link, linked entities, and SUPPORTS /
        CONTRADICTS links to other claims."""
        return service.get_claim(claim_id=claim_id, allow_online_lookup=allow_online_lookup)

    @mcp.tool()
    def find_paths(
        source_curie: str,
        target_curie: str,
        max_hops: int = 3,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Find bounded multi-hop biological paths (max_hops clamped to 1..4) between two entity CURIEs with supporting claim_ids per hop."""
        return service.find_paths(
            source_curie=source_curie,
            target_curie=target_curie,
            max_hops=max_hops,
            limit=limit,
        )

    @mcp.tool()
    def get_schema() -> dict[str, Any]:
        """Return dynamic governance node labels, Biolink edge types, Claim properties, and live graph counts."""
        return service.get_schema()

    @mcp.tool()
    def run_cypher_readonly(query: str, limit: int = 50) -> dict[str, Any]:
        """Execute a strictly read-only Cypher query against the active graph backend with a row cap (rejects all write/DDL clauses)."""
        return service.run_cypher_readonly(query=query, limit=limit)

    return mcp


def build_service(
    *,
    backend: str = "ladybug",
    db: Path = DEFAULT_DB,
    root: Path = ROOT,
    claims_dir: Path | None = DEFAULT_CLAIMS_DIR,
) -> NF1OracleService:
    """Construct a read-only `NF1OracleService` bound to either `LadybugBackend` or `Neo4jBackend`."""
    schema = load_governance_schema(root=root)
    if backend == "ladybug":
        adapter: GraphBackend = LadybugBackend(db_path=db, schema=schema)
    elif backend == "neo4j":
        adapter = Neo4jBackend(schema=schema)
    else:
        raise ValueError(f"Unsupported backend: {backend!r} (choose 'ladybug' or 'neo4j')")
    return NF1OracleService(backend=adapter, schema=schema, claims_dir=claims_dir)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: parse flags, initialize the read-only oracle backend, and serve over MCP."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--backend",
        choices=("ladybug", "neo4j"),
        default="ladybug",
        help="Graph backend to query (default: ladybug)",
    )
    ap.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help=f"Path to .lbug database when --backend ladybug (default: {DEFAULT_DB})",
    )
    ap.add_argument(
        "--claims-dir",
        type=Path,
        default=DEFAULT_CLAIMS_DIR,
        help=f"Path to accepted claims directory for source_quote enrichment (default: {DEFAULT_CLAIMS_DIR})",
    )
    ap.add_argument(
        "--transport",
        choices=("stdio", "sse", "streamable-http"),
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    args = ap.parse_args(argv)

    service = build_service(backend=args.backend, db=args.db, claims_dir=args.claims_dir)
    mcp = create_mcp_server(service)
    try:
        mcp.run(transport=args.transport)
    finally:
        service.backend.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
