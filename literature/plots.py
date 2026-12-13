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
                },
            )
            rec["claim_count"] += 1
            if folder == "accepted":
                rec["has_accepted"] = True
            if re.search(r"\bPMC\d+\b", str(claim.get("notes") or "")):
                rec["notes_has_pmc"] = True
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
        if bp in cache:
            rec["access_status"], rec["pmcid"] = cache[bp]
        else:
            rec["access_status"] = "open_access" if rec.get("notes_has_pmc") else "paywalled"
            rec["pmcid"] = ""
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
            "NIH Public Access\nPolicy (2008)",
            xy=(nih_x, y_top * 0.86),
            xytext=(nih_x - 2.3, y_top * 0.86),
            fontsize=8.6,
            color="#334155",
            ha="right",
            va="center",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#cbd5e1", alpha=0.95),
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
        "--access-output",
        type=Path,
        default=None,
        help="Output PNG path for the stacked OA vs paywalled plot (default: literature/papers_by_access_stacked.png).",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Do not query NCBI PMC ID Converter for uncached PMIDs; use cache/notes only.",
    )
    ns = parser.parse_args(argv)
    repo_root = ns.repo_root.resolve() if ns.repo_root else find_repo_root()
    out_path = ns.output if ns.output else (repo_root / "literature" / "papers_by_year_cdf.png")
    access_out = (
        ns.access_output
        if ns.access_output
        else (repo_root / "literature" / "papers_by_access_stacked.png")
    )
    cache_path = repo_root / "literature" / "paper_access.csv"

    papers = load_processed_papers(repo_root)
    papers = resolve_paper_access(papers, cache_path=cache_path, fetch_missing=not ns.no_fetch)

    cdf_summary = plot_papers_by_year_cdf(papers, output_path=out_path)
    access_summary = plot_access_by_year_stacked(papers, output_path=access_out)

    print(
        f"Literature CDF: total={cdf_summary['total_papers']} accepted={cdf_summary['accepted_papers']} "
        f"span={cdf_summary['oldest_year']}-{cdf_summary['newest_year']} ({cdf_summary['span_years']}y) "
        f"median={cdf_summary['median_year']} -> {cdf_summary['output_path']}"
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
