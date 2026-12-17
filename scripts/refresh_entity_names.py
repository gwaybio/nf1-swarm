#!/usr/bin/env python3
"""Backfill and refresh human-readable entity names in knowledge_graph/seeds/entity_names.csv.

WHY:
  Claims reference biological entities by canonical CURIEs (e.g., NCBIGene:4763, HP:0000957,
  CHEBI:90227, CVCL_0030). Without a populated entity_names.csv, newly extracted entities enter
  Neo4j, LadybugDB, README plots, and the MCP oracle as bare CURIEs ("id only").

WHAT:
  * Reuses load_inputs(validate=False) and make_plan() from scripts/build_graph.py (plus seed
    names parsed from knowledge_graph/seeds/0*.cypher) to identify every (id, label) entity pair
    missing from knowledge_graph/seeds/entity_names.csv.
  * Resolves missing CURIEs deterministically via authoritative public biomedical APIs:
      1. SRI Node Normalizer (batched POST, primary for genes, diseases, phenotypes, drugs, pathways)
      2. Cellosaurus REST API (fallback for CVCL_* cell lines)
      3. UniProt REST API (fallback for UniProtKB:* proteins)
      4. EBI OLS4 API (fallback for ontology CURIEs: HP, MP, GO, MONDO, CHEBI, EFO, NCIT, etc.)
  * Preserves all existing rows in knowledge_graph/seeds/entity_names.csv, appends newly resolved
    (id, label, name) rows sorted by (id, label), and writes deterministically with LF line endings.

WHAT IT DELIBERATELY DOES NOT DO:
  * Does not overwrite existing names in entity_names.csv or modify seed Cypher files.
  * Does not touch Neo4j, LadybugDB, or claim JSON files.
  * Never crashes on transient external API failures: logs a warning and writes whatever resolved.

USAGE:
  uv run python scripts/refresh_entity_names.py
  uv run python scripts/refresh_entity_names.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "knowledge_graph" / "seeds" / "entity_names.csv"

SRI_NODE_NORM_URL = "https://nodenormalization-sri.renci.org/1.5/get_normalized_nodes"
OLS4_TERMS_URL = "https://www.ebi.ac.uk/ols4/api/terms"
CELLOSAURUS_URL = "https://api.cellosaurus.org/cell-line/{acc}"
UNIPROT_URL = "https://rest.uniprot.org/uniprotkb/{acc}.json"

DEFAULT_BATCH_SIZE = 250
DEFAULT_WORKERS = 8


def _load_module(name: str, filename: str):
    p = Path(__file__).resolve().parent / filename
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _clean_name(raw: Any) -> str | None:
    if raw is None:
        return None
    s = " ".join(str(raw).split()).strip()
    return s if s else None


def load_existing_csv(csv_path: Path) -> dict[tuple[str, str], str]:
    """Read existing (id, label) -> name entries from entity_names.csv."""
    rows: dict[tuple[str, str], str] = {}
    if not csv_path.is_file():
        return rows
    with open(csv_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            ident = (row.get("id") or "").strip()
            label = (row.get("label") or "").strip()
            name = _clean_name(row.get("name"))
            if ident and label and name:
                rows[(ident, label)] = name
    return rows


def write_entity_names_csv(csv_path: Path, rows: dict[tuple[str, str], str]) -> None:
    """Write sorted (id, label, name) rows deterministically with LF line endings."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["id", "label", "name"])
        for (ident, label), name in sorted(rows.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            w.writerow([ident, label, name])


def find_missing_entities(
    root: Path = ROOT,
    csv_path: Path | None = None,
) -> tuple[dict[tuple[str, str], str], list[tuple[str, str]], int]:
    """Return (existing_csv_rows, missing_(id,label)_list, total_plan_entities)."""
    bg = _load_module("nf1_bg_refresh", "build_graph.py")
    us = _load_module("nf1_us_refresh", "update_stats.py")

    inp = bg.load_inputs(root=root, validate=False)
    plan = bg.make_plan(inp)
    seed = us.parse_seed_graph(plan["seed_files"], plan["entity_labels"], bg)

    target_csv = csv_path or (Path(root) / "knowledge_graph" / "seeds" / "entity_names.csv")
    existing = load_existing_csv(target_csv)
    existing_ids = {ident for ident, _lbl in existing}
    seed_named_ids = set(seed["names"].keys())

    missing: list[tuple[str, str]] = []
    for ident, label in sorted(plan["entities"].items()):
        if ident in existing_ids or ident in seed_named_ids:
            continue
        missing.append((ident, label))

    return existing, missing, len(plan["entities"])


def resolve_via_sri(
    curies: list[str],
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    timeout: float = 15.0,
    session: requests.Session | None = None,
) -> dict[str, str]:
    """Batch-resolve CURIEs via SRI Node Normalizer 1.5, returning {curie: canonical_name}."""
    if not curies:
        return {}
    sess = session or requests.Session()
    resolved: dict[str, str] = {}

    for start in range(0, len(curies), batch_size):
        batch = curies[start : start + batch_size]
        try:
            resp = sess.post(
                SRI_NODE_NORM_URL,
                json={"curies": batch, "conflate": False, "drug_chemical_conflate": True},
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            print(f"WARNING: SRI Node Normalizer batch {start}-{start + len(batch)} failed: {exc}", file=sys.stderr)
            continue

        if not isinstance(payload, dict):
            continue
        for curie in batch:
            entry = payload.get(curie)
            if not isinstance(entry, dict):
                continue
            label = _clean_name((entry.get("id") or {}).get("label"))
            if not label:
                for eq in entry.get("equivalent_identifiers") or []:
                    if isinstance(eq, dict):
                        label = _clean_name(eq.get("label"))
                        if label:
                            break
            if label:
                resolved[curie] = label

    return resolved


def resolve_via_cellosaurus(
    curie: str,
    *,
    timeout: float = 6.0,
    session: requests.Session | None = None,
) -> str | None:
    """Resolve a bare Cellosaurus accession (CVCL_*) to its canonical cell-line name."""
    if not curie.startswith("CVCL_"):
        return None
    sess = session or requests.Session()
    try:
        resp = sess.get(CELLOSAURUS_URL.format(acc=curie), params={"format": "json"}, timeout=timeout)
        if resp.status_code != 200:
            return None
        data = resp.json()
        cl_list = ((data.get("Cellosaurus") or {}).get("cell-line-list")) or []
        if not cl_list:
            return None
        name_list = cl_list[0].get("name-list") or []
        for entry in name_list:
            if isinstance(entry, dict) and entry.get("type") == "identifier":
                nm = _clean_name(entry.get("value"))
                if nm:
                    return nm
        for entry in name_list:
            if isinstance(entry, dict):
                nm = _clean_name(entry.get("value"))
                if nm:
                    return nm
    except Exception:
        return None
    return None


def resolve_via_uniprot(
    curie: str,
    *,
    timeout: float = 6.0,
    session: requests.Session | None = None,
) -> str | None:
    """Resolve a UniProtKB:* CURIE to its recommended protein name (or primary gene name)."""
    if not curie.startswith("UniProtKB:"):
        return None
    acc = curie.split(":", 1)[1].strip()
    if not acc:
        return None
    sess = session or requests.Session()
    try:
        resp = sess.get(UNIPROT_URL.format(acc=acc), timeout=timeout)
        if resp.status_code != 200:
            return None
        data = resp.json()
        pdesc = data.get("proteinDescription") or {}
        rec = ((pdesc.get("recommendedName") or {}).get("fullName") or {}).get("value")
        nm = _clean_name(rec)
        if nm:
            return nm
        for sub in pdesc.get("submissionNames") or []:
            nm = _clean_name(((sub or {}).get("fullName") or {}).get("value"))
            if nm:
                return nm
        for gene in data.get("genes") or []:
            nm = _clean_name(((gene or {}).get("geneName") or {}).get("value"))
            if nm:
                return nm
    except Exception:
        return None
    return None


def resolve_via_ols4(
    curie: str,
    *,
    timeout: float = 6.0,
    session: requests.Session | None = None,
) -> str | None:
    """Resolve an ontology CURIE (HP, MP, GO, MONDO, CHEBI, EFO, NCIT, etc.) via EBI OLS4."""
    if ":" not in curie:
        return None
    sess = session or requests.Session()
    try:
        resp = sess.get(OLS4_TERMS_URL, params={"obo_id": curie, "size": 1}, timeout=timeout)
        if resp.status_code != 200:
            return None
        terms = ((resp.json().get("_embedded") or {}).get("terms")) or []
        if not terms:
            return None
        return _clean_name(terms[0].get("label"))
    except Exception:
        return None


def _resolve_single_fallback(ident: str, label: str) -> tuple[str, str, str | None, str]:
    """Dispatch one unresolved CURIE to its most appropriate fallback API."""
    if ident.startswith("CVCL_"):
        return ident, label, resolve_via_cellosaurus(ident), "cellosaurus"
    if ident.startswith("UniProtKB:"):
        return ident, label, resolve_via_uniprot(ident), "uniprot"
    if ":" in ident and not ident.startswith(("NC_", "CLINICALTRIALS:", "UMLS:", "PUBCHEM.COMPOUND:")):
        return ident, label, resolve_via_ols4(ident), "ols4"
    return ident, label, None, "none"


def resolve_missing_names(
    missing: list[tuple[str, str]],
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    workers: int = DEFAULT_WORKERS,
) -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    """Resolve missing (id, label) pairs via SRI Node Normalizer first, then targeted fallbacks."""
    resolved: dict[tuple[str, str], str] = {}
    source_counts = {"sri": 0, "cellosaurus": 0, "uniprot": 0, "ols4": 0}
    if not missing:
        return resolved, source_counts

    # 1. Primary: batched SRI Node Normalizer (skip bare CVCL_ and RefSeq NC_ which SRI doesn't index)
    sri_candidates = [ident for ident, _lbl in missing if ":" in ident and not ident.startswith("NC_")]
    sri_map = resolve_via_sri(sri_candidates, batch_size=batch_size)

    still_missing: list[tuple[str, str]] = []
    for ident, label in missing:
        if ident in sri_map:
            resolved[(ident, label)] = sri_map[ident]
            source_counts["sri"] += 1
        else:
            still_missing.append((ident, label))

    # 2. Fallbacks: Cellosaurus, UniProt, OLS4 in bounded thread pool
    if still_missing:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = [pool.submit(_resolve_single_fallback, ident, label) for ident, label in still_missing]
            for fut in as_completed(futs):
                ident, label, nm, src = fut.result()
                if nm:
                    resolved[(ident, label)] = nm
                    if src in source_counts:
                        source_counts[src] += 1

    return resolved, source_counts


def refresh_entity_names(
    *,
    root: Path = ROOT,
    csv_path: Path | None = None,
    dry_run: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
    workers: int = DEFAULT_WORKERS,
) -> dict[str, Any]:
    """Run full entity-name refresh and optionally write updated knowledge_graph/seeds/entity_names.csv."""
    target_csv = csv_path or (Path(root) / "knowledge_graph" / "seeds" / "entity_names.csv")
    existing, missing, total_entities = find_missing_entities(root=root, csv_path=target_csv)
    newly_resolved, source_counts = resolve_missing_names(missing, batch_size=batch_size, workers=workers)

    merged = dict(existing)
    merged.update(newly_resolved)
    if not dry_run and newly_resolved:
        write_entity_names_csv(target_csv, merged)

    still_unnamed = len(missing) - len(newly_resolved)
    return {
        "csv_path": target_csv,
        "total_entities": total_entities,
        "before_count": len(existing),
        "missing_before": len(missing),
        "newly_resolved": len(newly_resolved),
        "after_count": len(merged),
        "still_unnamed": still_unnamed,
        "by_source": source_counts,
        "dry_run": dry_run,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: repo root)")
    ap.add_argument("--csv", type=Path, default=None, help=f"Path to entity_names.csv (default: {DEFAULT_CSV})")
    ap.add_argument("--dry-run", action="store_true", help="Resolve names and print report without writing CSV")
    ap.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE, help="SRI batch size (default: 250)")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="Fallback HTTP worker threads (default: 8)")
    a = ap.parse_args(argv)

    rep = refresh_entity_names(
        root=a.root,
        csv_path=a.csv,
        dry_run=a.dry_run,
        batch_size=a.batch_size,
        workers=a.workers,
    )
    mode = " [DRY RUN]" if rep["dry_run"] else ""
    print(
        f"entity_names.csv{mode}: {rep['before_count']} -> {rep['after_count']} named "
        f"(+{rep['newly_resolved']} resolved from {rep['missing_before']} missing; "
        f"{rep['still_unnamed']} still id-only) | sources={rep['by_source']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
