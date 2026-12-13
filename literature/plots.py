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
import json
import re
from collections import Counter
from pathlib import Path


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
                    "source_doi": claim.get("source_doi"),
                    "author": author_map.get(bare_pmid, ""),
                    "year": year,
                    "has_accepted": False,
                    "claim_count": 0,
                },
            )
            rec["claim_count"] += 1
            if folder == "accepted":
                rec["has_accepted"] = True
            if year is not None and (rec["year"] is None or year < rec["year"]):
                rec["year"] = year

    return sorted(papers.values(), key=lambda r: (r["year"] or 9999, r["key"]))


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
    ns = parser.parse_args(argv)
    repo_root = ns.repo_root.resolve() if ns.repo_root else find_repo_root()
    out_path = ns.output if ns.output else (repo_root / "literature" / "papers_by_year_cdf.png")

    papers = load_processed_papers(repo_root)
    summary = plot_papers_by_year_cdf(papers, output_path=out_path)
    print(
        f"Literature CDF: total={summary['total_papers']} accepted={summary['accepted_papers']} "
        f"span={summary['oldest_year']}-{summary['newest_year']} ({summary['span_years']}y) "
        f"median={summary['median_year']} -> {summary['output_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
