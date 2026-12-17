#!/usr/bin/env python3
"""Reusable visualization functions for the NF1 primary literature corpus.

Imported by `literature/literature_analysis.ipynb` and invoked automatically by
`.github/workflows/update-stats.yml` to refresh figures embedded in `README.md`.

Usage:
    uv run --extra docs python literature/plots.py
    uv run --extra docs python literature/plots.py --output literature/papers_by_year_cdf.png
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import urllib.request
from collections import Counter
from pathlib import Path

PMC_IDCONV_URL = (
    "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
    "?tool=nf1-swarm&email=nf1-swarm@example.org&format=json&ids="
)
ICITE_URL = "https://icite.od.nih.gov/api/pubs?fl=pmid,human,animal,molecular_cellular&pmids="
OPENALEX_URL = "https://api.openalex.org/works?per-page=100&select=ids,primary_topic&filter=pmid:"


def find_repo_root(start: Path | None = None) -> Path:
    """Locate the nf1-swarm repository root containing claims/ and literature/."""
    cur = (start or Path(__file__).resolve().parent).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / "claims").is_dir() and (candidate / "literature").is_dir():
            return candidate
    raise FileNotFoundError(f"Could not find nf1-swarm repo root from {cur}")


def _load_processed_authors(repo_root: Path) -> dict[str, str]:
    """Map bare numeric PMID -> short author label parsed from literature/processed.md."""
    processed_path = repo_root / "literature" / "processed.md"
    if not processed_path.is_file():
        return {}
    authors: dict[str, str] = {}
    for line in processed_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 2 or not cols[1].isdigit():
            continue
        citation, pmid = cols[0], cols[1]
        # Strip journal parenthetical and trailing year, e.g. "Klaber 1938 (...)" -> "Klaber",
        # "Xu et al. 1990 (...)" -> "Xu et al."
        head = citation.split("(", 1)[0].strip()
        head = re.sub(r"\s+\b(18|19|20)\d{2}[a-z]?\b.*$", "", head).strip(" ,;-–—")
        if head:
            authors[pmid] = head
    return authors


def load_processed_papers(repo_root: Path) -> list[dict]:
    """Load unique processed papers across claims/{accepted,pending,rejected}.

    Deduplicates by source_pmid (preferred) or source_doi and extracts the
    earliest publication year from source_date.
    """
    author_map = _load_processed_authors(repo_root)
    papers: dict[str, dict] = {}
    for folder in ("accepted", "pending", "rejected"):
        d = repo_root / "claims" / folder
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                claim = json.loads(f.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            key = claim.get("source_pmid") or claim.get("source_doi")
            if not key:
                continue
            sd = str(claim.get("source_date") or "")
            ym = re.match(r"^(\d{4})", sd)
            year = int(ym.group(1)) if ym else None
            bare_pmid = re.sub(r"^PMID:\s*", "", str(claim.get("source_pmid") or ""), flags=re.IGNORECASE).strip()

            rec = papers.setdefault(
                key,
                {
                    "key": key,
                    "source_pmid": claim.get("source_pmid"),
                    "bare_pmid": bare_pmid if bare_pmid.isdigit() else "",
                    "source_doi": claim.get("source_doi"),
                    "author": author_map.get(bare_pmid, ""),
                    "year": year,
                    "has_accepted": False,
                    "claim_count": 0,
                    "notes_has_pmc": False,
                    "notes_has_oa_source": False,
                },
            )
            rec["claim_count"] += 1
            if folder == "accepted":
                rec["has_accepted"] = True
            notes_str = str(claim.get("notes") or "")
            if re.search(r"\bPMC\d+\b", notes_str):
                rec["notes_has_pmc"] = True
            if re.search(r"\b(?:unpaywall_pdf|unpaywall|europe_pmc_xml|europe\s+pmc)\b", notes_str, re.IGNORECASE):
                rec["notes_has_oa_source"] = True
            if year is not None and (rec["year"] is None or year < rec["year"]):
                rec["year"] = year

    return sorted(papers.values(), key=lambda r: (r["year"] or 9999, r["key"]))


def resolve_paper_access(
    papers: list[dict],
    cache_path: Path,
    *,
    fetch_missing: bool = True,
) -> list[dict]:
    """Attach `access_status` ('open_access' or 'paywalled') to each processed paper.

    Uses a lightweight committed CSV cache (`literature/paper_access.csv`) backed by
    NCBI's official PMC ID Converter API (batched 150 PMIDs/request) for any newly
    processed PMIDs not yet cached. Gracefully falls back to claim notes if offline.
    """
    cache: dict[str, tuple[str, str]] = {}
    if cache_path.is_file():
        with cache_path.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                pmid = (row.get("pmid") or "").strip()
                status = (row.get("access_status") or "").strip()
                pmcid = (row.get("pmcid") or "").strip()
                if pmid and status in ("open_access", "paywalled"):
                    cache[pmid] = (status, pmcid)

    missing_pmids = sorted(
        {
            p["bare_pmid"]
            for p in papers
            if p.get("bare_pmid") and p["bare_pmid"] not in cache
        }
    )

    updated = False
    if fetch_missing and missing_pmids:
        for i in range(0, len(missing_pmids), 150):
            batch = missing_pmids[i : i + 150]
            try:
                req = urllib.request.Request(
                    PMC_IDCONV_URL + ",".join(batch),
                    headers={"User-Agent": "nf1-swarm/1.0"},
                )
                with urllib.request.urlopen(req, timeout=20) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                seen_in_batch: set[str] = set()
                for rec in payload.get("records", []):
                    p_id = str(rec.get("pmid") or rec.get("requested-id") or "").strip()
                    pmcid = str(rec.get("pmcid") or "").strip()
                    if p_id:
                        seen_in_batch.add(p_id)
                        status = "open_access" if pmcid else "paywalled"
                        cache[p_id] = (status, pmcid)
                        updated = True
                for p_id in batch:
                    if p_id not in seen_in_batch:
                        cache[p_id] = ("paywalled", "")
                        updated = True
            except Exception:
                # Offline or transient NCBI error: leave uncached for fallback below
                break

    if updated:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(["pmid", "access_status", "pmcid"])
            for pmid in sorted(cache, key=lambda x: int(x) if x.isdigit() else 0):
                status, pmcid = cache[pmid]
                writer.writerow([pmid, status, pmcid])

    enriched: list[dict] = []
    for p in papers:
        rec = dict(p)
        bp = rec.get("bare_pmid") or ""
        notes_oa = bool(rec.get("notes_has_pmc") or rec.get("notes_has_oa_source"))
        if bp in cache:
            status, pmcid = cache[bp]
            if status == "paywalled" and notes_oa:
                status = "open_access"
                cache[bp] = (status, pmcid)
                updated = True
            rec["access_status"], rec["pmcid"] = status, pmcid
        else:
            rec["access_status"] = "open_access" if notes_oa else "paywalled"
            rec["pmcid"] = ""
        enriched.append(rec)

    if updated:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(["pmid", "access_status", "pmcid"])
            for pmid in sorted(cache, key=lambda x: int(x) if x.isdigit() else 0):
                status, pmcid = cache[pmid]
                writer.writerow([pmid, status, pmcid])

    return enriched


def resolve_paper_fields(
    papers: list[dict],
    cache_path: Path,
    *,
    fetch_missing: bool = True,
) -> list[dict]:
    """Attach NIH iCite translational domain and OpenAlex primary subfield to processed papers.

    Uses a lightweight committed CSV cache (`literature/paper_fields.csv`) so CI only
    queries newly processed PMIDs. Falls back cleanly if offline.
    """
    cache: dict[str, dict[str, str]] = {}
    if cache_path.is_file():
        with cache_path.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                pmid = (row.get("pmid") or "").strip()
                if pmid:
                    cache[pmid] = {
                        "icite_domain": (row.get("icite_domain") or "").strip(),
                        "openalex_field": (row.get("openalex_field") or "").strip(),
                        "openalex_subfield": (row.get("openalex_subfield") or "").strip(),
                    }

    missing_icite = sorted(
        {
            p["bare_pmid"]
            for p in papers
            if p.get("bare_pmid") and not (cache.get(p["bare_pmid"]) or {}).get("icite_domain")
        }
    )
    missing_oa = sorted(
        {
            p["bare_pmid"]
            for p in papers
            if p.get("bare_pmid") and not (cache.get(p["bare_pmid"]) or {}).get("openalex_subfield")
        }
    )

    updated = False
    if fetch_missing and missing_icite:
        for i in range(0, len(missing_icite), 200):
            batch = missing_icite[i : i + 200]
            try:
                req = urllib.request.Request(
                    ICITE_URL + ",".join(batch),
                    headers={"User-Agent": "nf1-swarm/1.0"},
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                seen: set[str] = set()
                for rec in payload.get("data", []):
                    p_id = str(rec.get("pmid") or "").strip()
                    if not p_id:
                        continue
                    seen.add(p_id)
                    h = float(rec.get("human") or 0.0)
                    a = float(rec.get("animal") or 0.0)
                    m = float(rec.get("molecular_cellular") or 0.0)
                    if h + a + m > 0:
                        dom = max(
                            ("Human / Clinical", h),
                            ("Molecular / Cellular", m),
                            ("Animal Model", a),
                            key=lambda x: x[1],
                        )[0]
                    else:
                        dom = "Unclassified"
                    entry = cache.setdefault(
                        p_id, {"icite_domain": "", "openalex_field": "", "openalex_subfield": ""}
                    )
                    entry["icite_domain"] = dom
                    updated = True
                for p_id in batch:
                    if p_id not in seen:
                        entry = cache.setdefault(
                            p_id, {"icite_domain": "", "openalex_field": "", "openalex_subfield": ""}
                        )
                        if not entry["icite_domain"]:
                            entry["icite_domain"] = "Unclassified"
                            updated = True
            except Exception:
                break

    if fetch_missing and missing_oa:
        for i in range(0, len(missing_oa), 50):
            batch = missing_oa[i : i + 50]
            try:
                req = urllib.request.Request(
                    OPENALEX_URL + "|".join(batch),
                    headers={"User-Agent": "nf1-swarm/1.0 (mailto:nf1-swarm@example.org)"},
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                seen: set[str] = set()
                for work in payload.get("results", []):
                    pmid_url = (work.get("ids") or {}).get("pmid") or ""
                    p_id = pmid_url.rstrip("/").split("/")[-1].strip()
                    if not p_id:
                        continue
                    seen.add(p_id)
                    pt = work.get("primary_topic") or {}
                    sf = ((pt.get("subfield") or {}).get("display_name") or "").strip() or "Unclassified"
                    fl = ((pt.get("field") or {}).get("display_name") or "").strip() or "Unclassified"
                    entry = cache.setdefault(
                        p_id, {"icite_domain": "", "openalex_field": "", "openalex_subfield": ""}
                    )
                    entry["openalex_field"] = fl
                    entry["openalex_subfield"] = sf
                    updated = True
                for p_id in batch:
                    if p_id not in seen:
                        entry = cache.setdefault(
                            p_id, {"icite_domain": "", "openalex_field": "", "openalex_subfield": ""}
                        )
                        if not entry["openalex_subfield"]:
                            entry["openalex_subfield"] = "Unclassified"
                            updated = True
            except Exception:
                break

    if updated:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(["pmid", "icite_domain", "openalex_field", "openalex_subfield"])
            for pmid in sorted(cache, key=lambda x: int(x) if x.isdigit() else 0):
                e = cache[pmid]
                writer.writerow([pmid, e["icite_domain"], e["openalex_field"], e["openalex_subfield"]])

    enriched: list[dict] = []
    for p in papers:
        rec = dict(p)
        bp = rec.get("bare_pmid") or ""
        e = cache.get(bp) or {}
        rec["icite_domain"] = e.get("icite_domain") or "Unclassified"
        rec["openalex_field"] = e.get("openalex_field") or "Unclassified"
        rec["openalex_subfield"] = e.get("openalex_subfield") or "Unclassified"
        enriched.append(rec)
    return enriched


def plot_papers_by_year_cdf(
    papers: list[dict],
    output_path: Path,
    title: str = "NF1 Literature Compiled Over Time (Cumulative Distribution)",
) -> dict:
    """Plot the cumulative distribution (CDF) of processed NF1 papers by publication year.

    Saves a publication-ready PNG to `output_path` and returns summary statistics.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    dated = [p for p in papers if p.get("year") is not None]
    if not dated:
        raise ValueError("No papers with valid publication years found.")

    years_all = sorted(p["year"] for p in dated)
    years_acc = sorted(p["year"] for p in dated if p.get("has_accepted"))

    min_yr, max_yr = years_all[0], years_all[-1]
    grid = np.arange(min_yr, max_yr + 1)

    counts_all = Counter(years_all)
    counts_acc = Counter(years_acc)
    cum_all = np.cumsum([counts_all.get(int(y), 0) for y in grid])
    cum_acc = np.cumsum([counts_acc.get(int(y), 0) for y in grid])

    total_all = int(cum_all[-1])
    total_acc = int(cum_acc[-1])
    median_yr = int(np.median(years_all))
    q25, q75 = int(np.percentile(years_all, 25)), int(np.percentile(years_all, 75))

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#cbd5e1",
            "axes.linewidth": 0.9,
        }
    )

    fig, ax = plt.subplots(figsize=(9.5, 4.8), dpi=200)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("#fafcff")

    ax.fill_between(grid, 0, cum_all, step="post", color="#0f766e", alpha=0.10)
    ax.step(
        grid,
        cum_all,
        where="post",
        color="#0f766e",
        linewidth=2.4,
        label=f"All processed papers (n = {total_all:,})",
    )
    ax.step(
        grid,
        cum_acc,
        where="post",
        color="#2563eb",
        linewidth=1.8,
        linestyle="--",
        label=f"Papers with accepted claims (n = {total_acc:,})",
    )

    y_top = total_all * 1.12
    ax.set_ylim(0, y_top)

    ax_pct = ax.twinx()
    ax_pct.set_ylim(0, (y_top / total_all) * 100)
    ax_pct.set_ylabel("Cumulative share of corpus (%)", fontsize=10.5, color="#475569", labelpad=8)
    ax_pct.tick_params(axis="y", colors="#475569", labelsize=9.5)
    ax_pct.spines["top"].set_visible(False)
    ax_pct.spines["right"].set_color("#cbd5e1")

    oldest_paper = min(dated, key=lambda p: (p["year"], p.get("key", "")))
    oldest_author = (oldest_paper.get("author") or "").strip()
    oldest_label = (
        f"Oldest paper\n{oldest_author} ({min_yr})"
        if oldest_author
        else f"Oldest paper\n({min_yr})"
    )

    if min_yr <= max_yr:
        ax.axvline(min_yr, color="#64748b", linestyle=":", linewidth=1.1, alpha=0.8)
        ax.scatter([min_yr], [cum_all[0]], color="#64748b", s=24, zorder=5)
        ax.annotate(
            oldest_label,
            xy=(min_yr, cum_all[0] + max(1, total_all * 0.008)),
            xytext=(min_yr + max(2, (max_yr - min_yr) * 0.06), y_top * 0.17),
            fontsize=8.8,
            color="#334155",
            ha="left",
            va="center",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#cbd5e1", alpha=0.95),
            arrowprops=dict(arrowstyle="-|>", color="#64748b", lw=0.9, shrinkA=2, shrinkB=2),
        )

    if min_yr <= 1990 <= max_yr:
        ax.axvline(1990, color="#64748b", linestyle=":", linewidth=1.1, alpha=0.8)
        ax.annotate(
            "NF1 gene cloned\n(1990)",
            xy=(1990, y_top * 0.44),
            xytext=(1981, y_top * 0.44),
            fontsize=8.8,
            color="#334155",
            ha="right",
            va="center",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#cbd5e1", alpha=0.95),
            arrowprops=dict(arrowstyle="-|>", color="#64748b", lw=0.9, shrinkA=2, shrinkB=2),
        )

    x_max = max(max_yr, 2025)

    if min_yr <= 2020 <= x_max:
        ax.axvline(2020, color="#64748b", linestyle=":", linewidth=1.1, alpha=0.8)
        ax.annotate(
            "Selumetinib FDA\napproval (2020)",
            xy=(2020, y_top * 0.28),
            xytext=(2016, y_top * 0.28),
            fontsize=8.6,
            color="#334155",
            ha="right",
            va="center",
            bbox=dict(boxstyle="round,pad=0.28", fc="white", ec="#cbd5e1", alpha=0.95),
            arrowprops=dict(arrowstyle="-|>", color="#64748b", lw=0.9, shrinkA=2, shrinkB=2),
        )

    if min_yr <= 2025 <= x_max:
        ax.axvline(2025, color="#64748b", linestyle=":", linewidth=1.1, alpha=0.8)
        ax.annotate(
            "Mirdametinib FDA\napproval (2025)",
            xy=(2025, y_top * 0.11),
            xytext=(2019, y_top * 0.11),
            fontsize=8.6,
            color="#334155",
            ha="right",
            va="center",
            bbox=dict(boxstyle="round,pad=0.28", fc="white", ec="#cbd5e1", alpha=0.95),
            arrowprops=dict(arrowstyle="-|>", color="#64748b", lw=0.9, shrinkA=2, shrinkB=2),
        )

    med_y = int(cum_all[median_yr - min_yr])
    ax.scatter([median_yr], [med_y], color="#0f766e", s=44, zorder=5)
    ax.annotate(
        f"Median year: {median_yr}\n(IQR: {q25}–{q75})",
        xy=(median_yr, med_y),
        xytext=(max(min_yr + 4, max(1999, median_yr - 8)), min(y_top * 0.80, med_y + y_top * 0.22)),
        fontsize=8.8,
        fontweight="bold",
        color="#0f766e",
        ha="center",
        bbox=dict(boxstyle="round,pad=0.32", fc="#f0fdfa", ec="#5eead4", alpha=0.96),
        arrowprops=dict(arrowstyle="-|>", color="#0f766e", lw=1.0),
    )

    ax.set_xlim(min_yr - 2, x_max + 2)
    ax.set_xlabel("Publication year", fontsize=11, fontweight="bold", color="#1e293b", labelpad=6)
    ax.set_ylabel("Cumulative papers processed", fontsize=11, fontweight="bold", color="#1e293b", labelpad=8)
    ax.set_title(
        f"{title}\nSpan: {min_yr}–{max_yr} ({max_yr - min_yr} years of NF1 primary literature)",
        fontsize=12.5,
        fontweight="bold",
        color="#0f172a",
        pad=12,
    )
    ax.grid(True, linestyle="--", linewidth=0.6, color="#cbd5e1", alpha=0.7)
    ax.spines["top"].set_visible(False)
    ax.tick_params(axis="both", colors="#334155", labelsize=9.5)
    ax.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=9.2)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    return {
        "total_papers": total_all,
        "accepted_papers": total_acc,
        "oldest_year": min_yr,
        "newest_year": max_yr,
        "span_years": max_yr - min_yr,
        "median_year": median_yr,
        "iqr": (q25, q75),
        "output_path": str(output_path),
    }


def plot_access_by_year_stacked(
    papers: list[dict],
    output_path: Path,
    *,
    bin_years: int = 5,
    title: str = "Processed NF1 Papers by Publication Era and Access Type",
) -> dict:
    """Plot a stacked bar chart of processed papers (Open Access vs Paywalled) by 5-year bin.

    Plots ONLY papers already processed in `claims/` (no unprocessed queue items).
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    dated = [p for p in papers if p.get("year") is not None]
    if not dated:
        raise ValueError("No processed papers with valid publication years found.")

    years = [p["year"] for p in dated]
    start_bin = (min(years) // bin_years) * bin_years
    end_bin = (max(years) // bin_years) * bin_years
    bins = list(range(start_bin, end_bin + 1, bin_years))

    oa_counts = Counter()
    pay_counts = Counter()
    for p in dated:
        b = (p["year"] // bin_years) * bin_years
        if p.get("access_status") == "open_access":
            oa_counts[b] += 1
        else:
            pay_counts[b] += 1

    oa_vals = np.array([oa_counts.get(b, 0) for b in bins], dtype=int)
    pay_vals = np.array([pay_counts.get(b, 0) for b in bins], dtype=int)
    totals = oa_vals + pay_vals

    total_oa = int(oa_vals.sum())
    total_pay = int(pay_vals.sum())
    total_all = total_oa + total_pay
    oa_pct = (100.0 * total_oa / total_all) if total_all else 0.0
    pay_pct = (100.0 * total_pay / total_all) if total_all else 0.0

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#cbd5e1",
            "axes.linewidth": 0.9,
        }
    )

    fig, ax = plt.subplots(figsize=(9.5, 4.6), dpi=200)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("#fafcff")

    x = np.arange(len(bins))
    width = 0.78

    # Paywalled on bottom (amber) so it stays clearly visible and grows from baseline;
    # Open Access (PMC) stacked on top (teal).
    ax.bar(
        x,
        pay_vals,
        width=width,
        color="#d97706",
        edgecolor="white",
        linewidth=0.6,
        label=f"Paywalled / Non-PMC (n = {total_pay:,}, {pay_pct:.1f}%)",
    )
    ax.bar(
        x,
        oa_vals,
        bottom=pay_vals,
        width=width,
        color="#0f766e",
        edgecolor="white",
        linewidth=0.6,
        label=f"Open Access / PMC (n = {total_oa:,}, {oa_pct:.1f}%)",
    )

    # Annotate non-zero totals above each bar cleanly
    y_max = int(totals.max()) if len(totals) else 1
    y_top = max(5, y_max * 1.18)
    ax.set_ylim(0, y_top)
    for xi, tot, pv in zip(x, totals, pay_vals):
        if tot > 0:
            ax.text(
                xi,
                tot + y_top * 0.015,
                str(tot),
                ha="center",
                va="bottom",
                fontsize=8.2,
                color="#334155",
                fontweight="bold",
            )

    # Mark 2008 NIH Public Access Policy (positioned accurately inside its bin)
    if start_bin <= 2008 <= end_bin + bin_years - 1:
        nih_x = (2008 - (start_bin + bin_years / 2.0)) / bin_years
        ax.axvline(nih_x, color="#64748b", linestyle=":", linewidth=1.2, alpha=0.85)
        ax.annotate(
            "NIH Public Access Policy (2008)\nMandates PMC deposit for NIH-funded papers",
            xy=(nih_x, y_top * 0.85),
            xytext=(nih_x - 1.8, y_top * 0.85),
            fontsize=8.3,
            color="#334155",
            ha="right",
            va="center",
            bbox=dict(boxstyle="round,pad=0.32", fc="white", ec="#cbd5e1", alpha=0.95),
            arrowprops=dict(arrowstyle="-|>", color="#64748b", lw=0.9, shrinkA=2, shrinkB=2),
        )

    labels = [f"{b}–{str(b + bin_years - 1)[-2:]}" for b in bins]
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=40, ha="right", fontsize=8.5, color="#334155")
    ax.set_xlabel(f"Publication period ({bin_years}-year bins)", fontsize=10.8, fontweight="bold", color="#1e293b", labelpad=6)
    ax.set_ylabel("Processed papers", fontsize=11, fontweight="bold", color="#1e293b", labelpad=8)
    ax.set_title(
        f"{title}\nProcessed corpus only (n = {total_all:,} papers; {min(years)}–{max(years)})",
        fontsize=12.3,
        fontweight="bold",
        color="#0f172a",
        pad=12,
    )
    ax.grid(True, axis="y", linestyle="--", linewidth=0.6, color="#cbd5e1", alpha=0.7)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="y", colors="#334155", labelsize=9.5)
    ax.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#cbd5e1", fontsize=9.2)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    return {
        "total_papers": total_all,
        "open_access_papers": total_oa,
        "paywalled_papers": total_pay,
        "open_access_pct": round(oa_pct, 1),
        "paywalled_pct": round(pay_pct, 1),
        "output_path": str(output_path),
    }


def _shorten_subfield(name: str, max_len: int = 28) -> str:
    """Shorten overly long OpenAlex subfield names cleanly for direct line labels."""
    abbrevs = {
        "Cellular and Molecular Neuroscience": "Cell. & Mol. Neuroscience",
        "Developmental Neuroscience": "Devel. Neuroscience",
        "Radiology, Nuclear Medicine and Imaging": "Radiology & Imaging",
        "Pediatrics, Perinatology and Child Health": "Pediatrics & Child Health",
    }
    if name in abbrevs:
        return abbrevs[name]
    return name if len(name) <= max_len else (name[: max_len - 1].rstrip() + "…")


def _place_direct_labels(
    ax,
    items: list[tuple[float, str, str, bool]],
    x_end: float,
    x_label: float,
    *,
    min_frac_gap: float = 0.085,
) -> None:
    """Place non-overlapping color-matched direct labels at the right edge of an axes.

    Computes spacing in axes-fraction space (works cleanly for both linear and symlog y-axes).
    Each item is `(y_data, text, color, is_bold)`.
    """
    if not items:
        return
    # Map data y -> axes fraction [0, 1] using the current axes y-scale transform
    to_disp = ax.transData.transform
    to_axes = ax.transAxes.inverted().transform

    mapped = []
    for y_val, text, color, is_bold in items:
        y_frac = float(to_axes(to_disp((x_end, y_val)))[1])
        mapped.append([y_frac, y_val, text, color, is_bold])

    # Sort ascending by axes-fraction y, then enforce minimum vertical gap
    mapped.sort(key=lambda r: (r[0], r[1]))
    placed = [r[0] for r in mapped]

    # Forward pass (push up)
    for i in range(1, len(placed)):
        if placed[i] - placed[i - 1] < min_frac_gap:
            placed[i] = placed[i - 1] + min_frac_gap

    # Keep inside [0.03, 0.97] via backward pass if overflowed top
    if placed[-1] > 0.97:
        shift = placed[-1] - 0.97
        placed = [y - shift for y in placed]
        for i in range(len(placed) - 2, -1, -1):
            if placed[i + 1] - placed[i] < min_frac_gap:
                placed[i] = placed[i + 1] - min_frac_gap
    if placed[0] < 0.03:
        shift = 0.03 - placed[0]
        placed = [min(0.97, y + shift) for y in placed]

    x_mid = x_end + (x_label - x_end) * 0.45
    from_axes = ax.transAxes.transform
    to_data = ax.transData.inverted().transform

    for y_placed_frac, (_, y_val, text, color, is_bold) in zip(placed, mapped):
        y_placed_data = float(to_data(from_axes((0.0, y_placed_frac)))[1])
        # Subtle leader line connecting curve endpoint to its direct label
        ax.plot(
            [x_end, x_mid, x_label - (x_label - x_end) * 0.08],
            [y_val, y_placed_data, y_placed_data],
            color=color,
            linewidth=0.95,
            alpha=0.55,
            clip_on=False,
        )
        ax.text(
            x_label,
            y_placed_data,
            text,
            color=color,
            fontsize=8.6,
            fontweight="bold" if is_bold else "normal",
            va="center",
            ha="left",
            clip_on=False,
        )


def plot_fields_cdf(
    papers: list[dict],
    output_path: Path,
    *,
    top_n_subfields: int = 8,
    title: str = "Processed NF1 Literature by Research Field Over Time",
) -> dict:
    """Plot a clean two-panel cumulative distribution (CDF) of processed papers by field.

    Top panel:    NIH iCite Triangle of Biomedicine (Human / Clinical, Molecular / Cellular, Animal Model).
    Bottom panel: OpenAlex Primary Subfield (top N subfields + Other subfields, symlog y-axis
                  with direct right-edge line labels for effortless readability).
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FixedFormatter, FixedLocator
    import numpy as np

    dated = [p for p in papers if p.get("year") is not None]
    if not dated:
        raise ValueError("No processed papers with valid publication years found.")

    years = [p["year"] for p in dated]
    min_yr, max_yr = min(years), max(years)
    grid = np.arange(min_yr, max_yr + 1)
    span = max(10, max_yr - min_yr)

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#cbd5e1",
            "axes.linewidth": 0.9,
        }
    )

    fig, (ax_top, ax_bot) = plt.subplots(
        2,
        1,
        figsize=(10.8, 7.8),
        dpi=200,
        sharex=True,
        gridspec_kw={"hspace": 0.24, "height_ratios": [1.0, 1.35]},
    )
    fig.patch.set_facecolor("white")

    x_end = float(max_yr)
    x_label = float(max_yr) + max(2.2, span * 0.032)

    # ── Panel A: NIH iCite Translational Domain ────────────────────────────────
    ax_top.set_facecolor("#fafcff")
    icite_specs = [
        ("Human / Clinical", "#2563eb", "-", 2.3),
        ("Molecular / Cellular", "#0f766e", "-", 2.3),
        ("Animal Model", "#d97706", "-", 2.3),
    ]
    icite_totals: dict[str, int] = {}
    icite_classified = sum(1 for p in dated if p.get("icite_domain") in {s[0] for s in icite_specs})
    top_labels: list[tuple[float, str, str, bool]] = []
    for domain, color, ls, lw in icite_specs:
        yc = Counter(p["year"] for p in dated if p.get("icite_domain") == domain)
        cum = np.cumsum([yc.get(int(y), 0) for y in grid])
        tot = int(cum[-1])
        icite_totals[domain] = tot
        pct = (100.0 * tot / icite_classified) if icite_classified else 0.0
        ax_top.step(grid, cum, where="post", color=color, linestyle=ls, linewidth=lw)
        ax_top.scatter([x_end], [tot], color=color, s=22, zorder=5, clip_on=False)
        top_labels.append((float(tot), f"{domain} ({tot:,}, {pct:.0f}%)", color, True))

    ax_top.set_ylim(0, max(5, max(icite_totals.values(), default=1) * 1.12))
    ax_top.set_xlim(min_yr - 2, max_yr + 1)
    ax_top.set_ylabel("Cumulative papers", fontsize=10.5, fontweight="bold", color="#1e293b", labelpad=8)
    ax_top.set_title(
        "A. Translational Domain (NIH iCite — Triangle of Biomedicine)",
        fontsize=11.0,
        fontweight="bold",
        color="#0f172a",
        loc="left",
        pad=8,
    )
    ax_top.grid(True, linestyle="--", linewidth=0.6, color="#cbd5e1", alpha=0.7)
    ax_top.spines["top"].set_visible(False)
    ax_top.spines["right"].set_visible(False)
    ax_top.tick_params(axis="both", colors="#334155", labelsize=9.3)

    # ── Panel B: OpenAlex Primary Subfield (Top N + Other, symlog + direct labels)
    ax_bot.set_facecolor("#fafcff")
    sf_counts = Counter(
        p.get("openalex_subfield") or "Unclassified"
        for p in dated
        if (p.get("openalex_subfield") or "Unclassified") != "Unclassified"
    )
    top_subfields = [sf for sf, _ in sf_counts.most_common(top_n_subfields)]
    sf_palette = [
        "#0f766e",  # teal
        "#dc2626",  # crimson
        "#7c3aed",  # violet
        "#0284c7",  # sky blue
        "#d97706",  # amber
        "#db2777",  # magenta
        "#16a34a",  # green
        "#4f46e5",  # indigo
        "#0891b2",  # cyan
        "#b45309",  # ochre
    ]
    oa_classified = sum(sf_counts.values())

    subfield_totals: dict[str, int] = {}
    bot_labels: list[tuple[float, str, str, bool]] = []
    max_bot_y = 1
    for idx, sf in enumerate(top_subfields):
        yc = Counter(p["year"] for p in dated if p.get("openalex_subfield") == sf)
        cum = np.cumsum([yc.get(int(y), 0) for y in grid])
        tot = int(cum[-1])
        subfield_totals[sf] = tot
        max_bot_y = max(max_bot_y, tot)
        color = sf_palette[idx % len(sf_palette)]
        ax_bot.step(grid, cum, where="post", color=color, linewidth=2.1 if idx < 3 else 1.7)
        ax_bot.scatter([x_end], [tot], color=color, s=18, zorder=5, clip_on=False)
        bot_labels.append((float(tot), f"{_shorten_subfield(sf)} ({tot:,})", color, idx < 3))

    other_sfs = [p for p in dated if p.get("openalex_subfield") not in set(top_subfields)]
    if other_sfs:
        n_other_cats = len(
            {p.get("openalex_subfield") for p in other_sfs if p.get("openalex_subfield") != "Unclassified"}
        )
        yc_other = Counter(p["year"] for p in other_sfs)
        cum_other = np.cumsum([yc_other.get(int(y), 0) for y in grid])
        tot_other = int(cum_other[-1])
        subfield_totals["Other"] = tot_other
        max_bot_y = max(max_bot_y, tot_other)
        other_lbl = (
            f"Other ({n_other_cats} subfields; {tot_other:,})"
            if n_other_cats > 1
            else f"Other ({tot_other:,})"
        )
        ax_bot.step(grid, cum_other, where="post", color="#64748b", linestyle="--", linewidth=1.6)
        ax_bot.scatter([x_end], [tot_other], color="#64748b", s=16, zorder=5, clip_on=False)
        bot_labels.append((float(tot_other), other_lbl, "#475569", False))

    ax_bot.set_yscale("symlog", linthresh=2, linscale=0.6)
    y_top_bot = max(10, max_bot_y * 1.35)
    ax_bot.set_ylim(0, y_top_bot)
    cand_ticks = [0, 1, 2, 5, 10, 25, 50, 100, 250, 500, 1000]
    ticks = [t for t in cand_ticks if t <= y_top_bot]
    ax_bot.yaxis.set_major_locator(FixedLocator(ticks))
    ax_bot.yaxis.set_major_formatter(FixedFormatter([f"{t:,}" for t in ticks]))

    ax_bot.set_xlim(min_yr - 2, max_yr + 1)
    ax_bot.set_xlabel("Publication year", fontsize=11, fontweight="bold", color="#1e293b", labelpad=6)
    ax_bot.set_ylabel("Cumulative papers (log scale)", fontsize=10.2, fontweight="bold", color="#1e293b", labelpad=8)
    ax_bot.set_title(
        f"B. Research Subfield (OpenAlex Primary Subfield — Top {len(top_subfields)} + Other)",
        fontsize=11.0,
        fontweight="bold",
        color="#0f172a",
        loc="left",
        pad=8,
    )
    ax_bot.grid(True, linestyle="--", linewidth=0.6, color="#cbd5e1", alpha=0.7)
    ax_bot.spines["top"].set_visible(False)
    ax_bot.spines["right"].set_visible(False)
    ax_bot.tick_params(axis="both", colors="#334155", labelsize=9.3)

    fig.suptitle(
        f"{title}\nProcessed corpus (n = {len(dated):,} papers; {min_yr}–{max_yr})",
        fontsize=12.6,
        fontweight="bold",
        color="#0f172a",
        y=0.975,
    )

    fig.subplots_adjust(top=0.89, bottom=0.08, left=0.08, right=0.72)
    # Place direct labels AFTER subplots_adjust so axes transforms are finalized
    _place_direct_labels(ax_top, top_labels, x_end=x_end, x_label=x_label, min_frac_gap=0.14)
    _place_direct_labels(ax_bot, bot_labels, x_end=x_end, x_label=x_label, min_frac_gap=0.095)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    return {
        "total_papers": len(dated),
        "icite_totals": icite_totals,
        "subfield_totals": subfield_totals,
        "output_path": str(output_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate NF1 literature corpus figures.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Path to the nf1-swarm repo root (auto-detected by default).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output PNG path for the papers-by-year CDF (default: literature/papers_by_year_cdf.png).",
    )
    parser.add_argument(
        "--field-output",
        type=Path,
        default=None,
        help="Output PNG path for the two-panel field CDF (default: literature/papers_by_field_cdf.png).",
    )
    parser.add_argument(
        "--access-output",
        type=Path,
        default=None,
        help="Output PNG path for the stacked OA vs paywalled plot (default: literature/papers_by_access_stacked.png).",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Do not query external APIs (PMC ID Converter / iCite / OpenAlex); use caches/fallbacks only.",
    )
    ns = parser.parse_args(argv)
    repo_root = ns.repo_root.resolve() if ns.repo_root else find_repo_root()
    out_path = ns.output if ns.output else (repo_root / "literature" / "papers_by_year_cdf.png")
    field_out = (
        ns.field_output
        if ns.field_output
        else (repo_root / "literature" / "papers_by_field_cdf.png")
    )
    access_out = (
        ns.access_output
        if ns.access_output
        else (repo_root / "literature" / "papers_by_access_stacked.png")
    )

    papers = load_processed_papers(repo_root)
    papers = resolve_paper_access(
        papers, cache_path=repo_root / "literature" / "paper_access.csv", fetch_missing=not ns.no_fetch
    )
    papers = resolve_paper_fields(
        papers, cache_path=repo_root / "literature" / "paper_fields.csv", fetch_missing=not ns.no_fetch
    )

    cdf_summary = plot_papers_by_year_cdf(papers, output_path=out_path)
    field_summary = plot_fields_cdf(papers, output_path=field_out)
    access_summary = plot_access_by_year_stacked(papers, output_path=access_out)

    print(
        f"Literature CDF: total={cdf_summary['total_papers']} accepted={cdf_summary['accepted_papers']} "
        f"span={cdf_summary['oldest_year']}-{cdf_summary['newest_year']} ({cdf_summary['span_years']}y) "
        f"median={cdf_summary['median_year']} -> {cdf_summary['output_path']}"
    )
    print(
        f"Literature Fields: total={field_summary['total_papers']} "
        f"icite={field_summary['icite_totals']} subfields={field_summary['subfield_totals']} "
        f"-> {field_summary['output_path']}"
    )
    print(
        f"Literature Access: total={access_summary['total_papers']} "
        f"oa={access_summary['open_access_papers']} ({access_summary['open_access_pct']}%) "
        f"paywalled={access_summary['paywalled_papers']} ({access_summary['paywalled_pct']}%) "
        f"-> {access_summary['output_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
