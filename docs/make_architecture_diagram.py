#!/usr/bin/env python3
"""Generate the human-facing nf1-swarm architecture diagram (docs/architecture.png).

Regenerate:
    uv run --extra docs python docs/make_architecture_diagram.py --output docs/architecture.png
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch


# High-contrast GitHub-native palette (readable on both GitHub light & dark themes)
PALETTE = {
    "bg": "#0d1117",
    "surface": "#161b22",
    "surface_alt": "#131922",
    "band": "#0f151e",
    "border": "#30363d",
    "text": "#f0f6fc",
    "subtext": "#c9d1d9",
    "muted": "#8b949e",
    "blue": "#58a6ff",
    "cyan": "#39c5cf",
    "amber": "#f0883e",
    "purple": "#bc8cff",
    "green": "#3fb950",
    "gold": "#e3b341",
    "coral": "#ff8b6a",
}

SANS = "DejaVu Sans"
MONO = "DejaVu Sans Mono"


def draw_box(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fc: str,
    ec: str,
    lw: float = 1.8,
    radius: float = 0.16,
    ls: str = "-",
    alpha: float = 1.0,
    zorder: int = 3,
) -> None:
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=fc,
        edgecolor=ec,
        linewidth=lw,
        linestyle=ls,
        alpha=alpha,
        zorder=zorder,
    )
    ax.add_patch(patch)


def draw_pill(
    ax: plt.Axes,
    cx: float,
    cy: float,
    w: float,
    h: float,
    label: str,
    *,
    fc: str,
    ec: str,
    text_color: str,
    fontsize: float = 7.4,
    font: str = SANS,
    zorder: int = 6,
) -> None:
    draw_box(
        ax,
        cx - w / 2,
        cy - h / 2,
        w,
        h,
        fc=fc,
        ec=ec,
        lw=1.1,
        radius=h / 2,
        zorder=zorder,
    )
    ax.text(
        cx,
        cy,
        label,
        color=text_color,
        fontsize=fontsize,
        fontweight="bold",
        ha="center",
        va="center",
        fontfamily=font,
        zorder=zorder + 1,
    )


def draw_arrow(
    ax: plt.Axes,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    color: str,
    lw: float = 2.0,
    ls: str = "-",
    alpha: float = 0.9,
    scale: float = 13,
    zorder: int = 5,
) -> None:
    ax.annotate(
        "",
        xy=(x2, y2),
        xytext=(x1, y1),
        arrowprops=dict(
            arrowstyle="-|>",
            color=color,
            lw=lw,
            linestyle=ls,
            alpha=alpha,
            mutation_scale=scale,
            shrinkA=0,
            shrinkB=0,
        ),
        zorder=zorder,
    )


def draw_polyline_arrow(
    ax: plt.Axes,
    points: list[tuple[float, float]],
    *,
    color: str,
    lw: float = 1.9,
    ls: str = "-",
    alpha: float = 0.88,
    scale: float = 13,
    zorder: int = 5,
) -> None:
    """Draw a clean orthogonal polyline ending in an arrowhead."""
    if len(points) < 2:
        return
    if len(points) > 2:
        xs = [p[0] for p in points[:-1]]
        ys = [p[1] for p in points[:-1]]
        ax.plot(xs, ys, color=color, lw=lw, ls=ls, alpha=alpha, solid_capstyle="round", zorder=zorder)
    x1, y1 = points[-2]
    x2, y2 = points[-1]
    draw_arrow(ax, x1, y1, x2, y2, color=color, lw=lw, ls=ls, alpha=alpha, scale=scale, zorder=zorder)


def build_diagram(outpath: Path) -> None:
    fig, ax = plt.subplots(figsize=(16, 9.7))
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 9.7)
    ax.axis("off")
    fig.patch.set_facecolor(PALETTE["bg"])
    ax.set_facecolor(PALETTE["bg"])

    # ------------------------------------------------------------------
    # HEADER
    # ------------------------------------------------------------------
    ax.text(
        0.5,
        9.28,
        "nf1-swarm — Agentic NF1 Knowledge Graph Architecture",
        color=PALETTE["text"],
        fontsize=19,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.text(
        0.5,
        8.88,
        "From primary NF1 biomedical literature to human-governed, evidence-graded LadybugDB & Neo4j graphs",
        color=PALETTE["muted"],
        fontsize=10.6,
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.plot([0.5, 15.5], [8.62, 8.62], color=PALETTE["border"], lw=1.2, zorder=2)

    # ------------------------------------------------------------------
    # BAND 1: INPUTS & EXTERNAL ORACLES
    # ------------------------------------------------------------------
    ax.text(
        0.5,
        8.38,
        "1 · INPUTS & EXTERNAL ORACLES",
        color=PALETTE["muted"],
        fontsize=9.2,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    # Left card: Biomedical Literature
    draw_box(ax, 0.5, 7.20, 7.25, 1.00, fc=PALETTE["surface"], ec=PALETTE["blue"], lw=1.8)
    ax.text(
        0.78,
        7.92,
        "NF1 Biomedical Literature",
        color=PALETTE["blue"],
        fontsize=11.6,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.text(
        0.78,
        7.52,
        "PubMed & PMC Open Access full text  ·  Local historical PDFs + OCR\nVerified PMID / DOI reading queue tracked via GitHub Issues",
        color=PALETTE["subtext"],
        fontsize=8.9,
        ha="left",
        va="center",
        linespacing=1.42,
        fontfamily=SANS,
    )

    # Right card: Ontology & KG Oracles
    draw_box(ax, 8.25, 7.20, 7.25, 1.00, fc=PALETTE["surface"], ec=PALETTE["cyan"], lw=1.8)
    ax.text(
        8.53,
        7.92,
        "External Ontology & KG Oracles",
        color=PALETTE["cyan"],
        fontsize=11.6,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.text(
        8.53,
        7.52,
        "SRI Name Resolver & Node Normalizer  (Biolink / Monarch CURIEs)\nRTX-KG2 TRAPI  (73+ biomedical sources for checks & corroboration)",
        color=PALETTE["subtext"],
        fontsize=8.9,
        ha="left",
        va="center",
        linespacing=1.42,
        fontfamily=SANS,
    )

    # ------------------------------------------------------------------
    # BAND 2: CORE CLAIM PIPELINE (6 stages, left to right)
    # ------------------------------------------------------------------
    draw_box(ax, 0.35, 4.18, 15.30, 2.66, fc=PALETTE["band"], ec=PALETTE["border"], lw=1.2, radius=0.20, zorder=1)
    ax.text(
        0.55,
        6.60,
        "2 · CLAIM PIPELINE",
        color=PALETTE["muted"],
        fontsize=9.2,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    # Positioned cleanly in the open zone between Archie (6.72) and Stan (14.36)
    ax.text(
        10.55,
        6.60,
        "Strict per-claim lifecycle  ·  Multiple papers run concurrently",
        color=PALETTE["muted"],
        fontsize=8.6,
        ha="center",
        va="center",
        fontfamily=SANS,
    )

    stages = [
        {
            "num": "1",
            "name": "Dirk",
            "role": "Extract",
            "color": PALETTE["blue"],
            "dashed": False,
            "badge": None,
            "lines": [
                "Falsifiable claims",
                "+ verbatim quotes",
                "from full text / PDFs",
            ],
            "foot": "pending_<hex>.json",
        },
        {
            "num": "2",
            "name": "Otto",
            "role": "Ground",
            "color": PALETTE["cyan"],
            "dashed": False,
            "badge": None,
            "lines": [
                "Map entities to",
                "Biolink / RTX-KG2",
                "canonical CURIEs",
            ],
            "foot": "semantic_triple",
        },
        {
            "num": "3",
            "name": "Archie",
            "role": "Fact-Check",
            "color": PALETTE["amber"],
            "dashed": True,
            "badge": "WHEN FLAGGED",
            "lines": [
                "Independent source",
                "& page-image audit",
                "for disputed claims",
            ],
            "foot": "verify / flag PI",
        },
        {
            "num": "4",
            "name": "Rey",
            "role": "PI Curate",
            "color": PALETTE["purple"],
            "dashed": False,
            "badge": None,
            "lines": [
                "Audit evidence,",
                "quote & strength",
                "accept → C####+",
            ],
            "foot": "reject → R####+",
        },
        {
            "num": "5",
            "name": "Kim",
            "role": "Build Graph",
            "color": PALETTE["green"],
            "dashed": False,
            "badge": None,
            "lines": [
                "Deterministic full",
                "rebuild from",
                "accepted claims",
            ],
            "foot": "ladybug / build_graph",
        },
        {
            "num": "6",
            "name": "Stan",
            "role": "Assertions",
            "color": PALETTE["gold"],
            "dashed": True,
            "badge": "ON QUESTION",
            "lines": [
                "Answer NF1 questions",
                "with scope & verdict",
                "(curated by Agnes)",
            ],
            "foot": "derived Assertions",
        },
    ]

    card_w = 2.18
    card_h = 1.96
    card_y = 4.34
    gap = 0.364  # 6*2.18 + 5*0.364 = 14.90 -> 0.55..15.45
    x0 = 0.55

    card_centers: list[float] = []
    for idx, st in enumerate(stages):
        cx = x0 + idx * (card_w + gap)
        center_x = cx + card_w / 2
        card_centers.append(center_x)

        draw_box(
            ax,
            cx,
            card_y,
            card_w,
            card_h,
            fc=PALETTE["surface"],
            ec=st["color"],
            lw=2.0,
            ls="--" if st["dashed"] else "-",
            radius=0.14,
            zorder=3,
        )

        # Stage number circle (lowered slightly for breathing room under top badges)
        top_offset = 0.36 if st["badge"] else 0.32
        num_circle = mpatches.Circle(
            (cx + 0.28, card_y + card_h - top_offset),
            0.16,
            facecolor=st["color"],
            edgecolor="none",
            zorder=5,
        )
        ax.add_patch(num_circle)
        ax.text(
            cx + 0.28,
            card_y + card_h - top_offset,
            st["num"],
            color=PALETTE["bg"],
            fontsize=9.2,
            fontweight="bold",
            ha="center",
            va="center",
            fontfamily=SANS,
            zorder=6,
        )

        # Agent name & short role
        ax.text(
            cx + 0.52,
            card_y + card_h - top_offset + 0.06,
            st["name"],
            color=PALETTE["text"],
            fontsize=11.6,
            fontweight="bold",
            ha="left",
            va="center",
            fontfamily=SANS,
            zorder=5,
        )
        ax.text(
            cx + 0.52,
            card_y + card_h - top_offset - 0.18,
            st["role"],
            color=st["color"],
            fontsize=8.9,
            fontweight="bold",
            ha="left",
            va="center",
            fontfamily=SANS,
            zorder=5,
        )

        # Optional badge straddling top edge
        if st["badge"]:
            draw_pill(
                ax,
                center_x,
                card_y + card_h + 0.02,
                1.44,
                0.24,
                st["badge"],
                fc=PALETTE["bg"],
                ec=st["color"],
                text_color=st["color"],
                fontsize=7.1,
                zorder=6,
            )

        # Body lines
        body_text = "\n".join(st["lines"])
        ax.text(
            center_x,
            card_y + 0.87,
            body_text,
            color=PALETTE["subtext"],
            fontsize=8.8,
            ha="center",
            va="center",
            linespacing=1.35,
            fontfamily=SANS,
            zorder=5,
        )

        # Footer code/status tag
        draw_box(
            ax,
            cx + 0.13,
            card_y + 0.13,
            card_w - 0.26,
            0.30,
            fc=PALETTE["bg"],
            ec=PALETTE["border"],
            lw=0.9,
            radius=0.07,
            zorder=4,
        )
        ax.text(
            center_x,
            card_y + 0.28,
            st["foot"],
            color=st["color"],
            fontsize=7.9,
            fontweight="bold",
            ha="center",
            va="center",
            fontfamily=MONO,
            zorder=5,
        )

        # Arrow to next stage
        if idx < len(stages) - 1:
            ax_x1 = cx + card_w + 0.04
            ax_x2 = cx + card_w + gap - 0.04
            ax_y = card_y + card_h / 2
            draw_arrow(
                ax,
                ax_x1,
                ax_y,
                ax_x2,
                ax_y,
                color=PALETTE["muted"],
                lw=2.0,
                scale=13,
            )

    # Clean orthogonal connectors from Band 1 -> Band 2 (ZERO text overlap!)
    # Literature -> Dirk (drops at x=2.45, cleanly right of "2 · CLAIM PIPELINE")
    draw_arrow(
        ax,
        2.45,
        7.20,
        2.45,
        card_y + card_h + 0.03,
        color=PALETTE["blue"],
        lw=2.0,
    )
    # Literature -> Archie (dashed straight drop for source verification)
    draw_arrow(
        ax,
        card_centers[2],
        7.20,
        card_centers[2],
        card_y + card_h + 0.17,
        color=PALETTE["amber"],
        lw=1.5,
        ls="--",
        alpha=0.78,
        scale=11,
    )
    # Oracles -> Otto (clean orthogonal elbow in corridor y=7.00 above Band 2)
    draw_polyline_arrow(
        ax,
        [
            (9.20, 7.20),
            (9.20, 7.00),
            (card_centers[1], 7.00),
            (card_centers[1], card_y + card_h + 0.03),
        ],
        color=PALETTE["cyan"],
        lw=2.0,
    )
    # Oracles -> Stan (dashed straight drop, cleanly right of subtitle)
    draw_arrow(
        ax,
        card_centers[5],
        7.20,
        card_centers[5],
        card_y + card_h + 0.17,
        color=PALETTE["gold"],
        lw=1.5,
        ls="--",
        alpha=0.78,
        scale=11,
    )

    # ------------------------------------------------------------------
    # BAND 3: TWO-LAYER STORAGE
    # ------------------------------------------------------------------
    ax.text(
        0.5,
        3.82,
        "3 · TWO-LAYER STORAGE",
        color=PALETTE["muted"],
        fontsize=9.2,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    storage_y = 2.08
    storage_h = 1.50

    # Layer 1: Git JSON Claims
    l1_x, l1_w = 0.50, 6.75
    draw_box(ax, l1_x, storage_y, l1_w, storage_h, fc=PALETTE["surface"], ec=PALETTE["purple"], lw=2.0)
    ax.text(
        l1_x + 0.26,
        storage_y + 1.20,
        "Git JSON Claims  (claims/)",
        color=PALETTE["purple"],
        fontsize=11.6,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        l1_x + l1_w - 1.15,
        storage_y + 1.20,
        1.85,
        0.27,
        "SOURCE OF TRUTH",
        fc="#211833",
        ec=PALETTE["purple"],
        text_color=PALETTE["purple"],
        fontsize=7.3,
    )
    ax.text(
        l1_x + 0.26,
        storage_y + 0.56,
        "• Folders: pending/ · secondary/ · accepted/ · rejected/\n"
        "• Verbatim quotes, ECO grades, bio context & curation history\n"
        "• Every bot commit attributed & co-authored by the human PI",
        color=PALETTE["subtext"],
        fontsize=8.6,
        ha="left",
        va="center",
        linespacing=1.52,
        fontfamily=SANS,
    )

    # Layer 2: Derived Knowledge Graphs (Neo4j + LadybugDB)
    l2_x, l2_w = 8.75, 6.75
    draw_box(ax, l2_x, storage_y, l2_w, storage_h, fc=PALETTE["surface"], ec=PALETTE["green"], lw=2.0)
    ax.text(
        l2_x + 0.26,
        storage_y + 1.20,
        "Derived Graphs: LadybugDB & Neo4j",
        color=PALETTE["green"],
        fontsize=11.4,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        l2_x + l2_w - 1.15,
        storage_y + 1.20,
        1.85,
        0.27,
        "REBUILT FROM JSON",
        fc="#112618",
        ec=PALETTE["green"],
        text_color=PALETTE["green"],
        fontsize=7.3,
    )
    ax.text(
        l2_x + 0.26,
        storage_y + 0.56,
        "• 13 node types & 19 typed Biolink edges with full provenance\n"
        "• LadybugDB primary (.lbug + BM25 FTS) · Neo4j secondary mirror\n"
        "• Read-only MCP Oracle (mcp_oracle.py) & 14-check CI parity",
        color=PALETTE["subtext"],
        fontsize=8.5,
        ha="left",
        va="center",
        linespacing=1.52,
        fontfamily=SANS,
    )

    # Bold connector Layer 1 -> Layer 2
    mid_y = storage_y + storage_h / 2
    draw_arrow(ax, l1_x + l1_w + 0.08, mid_y, l2_x - 0.08, mid_y, color=PALETTE["green"], lw=2.8, scale=16)
    ax.text(
        (l1_x + l1_w + l2_x) / 2,
        mid_y + 0.30,
        "build_ladybug.py\nbuild_graph.py",
        color=PALETTE["green"],
        fontsize=7.7,
        fontweight="bold",
        ha="center",
        va="center",
        linespacing=1.22,
        fontfamily=MONO,
    )
    ax.text(
        (l1_x + l1_w + l2_x) / 2,
        mid_y - 0.24,
        "deterministic\nrebuild",
        color=PALETTE["muted"],
        fontsize=7.9,
        ha="center",
        va="center",
        linespacing=1.22,
        fontfamily=SANS,
    )

    # Vertical connectors Band 2 -> Band 3
    # Rey -> claims/ (clean elbow in corridor y=3.94)
    draw_polyline_arrow(
        ax,
        [
            (card_centers[3], card_y),
            (card_centers[3], 3.94),
            (5.50, 3.94),
            (5.50, storage_y + storage_h + 0.03),
        ],
        color=PALETTE["purple"],
        lw=2.0,
    )
    ax.text(
        7.38,
        4.01,
        "curated claims",
        color=PALETTE["purple"],
        fontsize=8.1,
        fontweight="bold",
        ha="center",
        va="bottom",
        fontfamily=SANS,
    )

    # Kim -> Neo4j (straight drop)
    draw_arrow(
        ax,
        card_centers[4],
        card_y,
        card_centers[4],
        storage_y + storage_h + 0.03,
        color=PALETTE["green"],
        lw=2.0,
    )
    ax.text(
        card_centers[4] + 0.14,
        3.92,
        "materializes graph",
        color=PALETTE["green"],
        fontsize=8.1,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    # ------------------------------------------------------------------
    # BAND 4: ORCHESTRATION, OPS & SCIENTIFIC GOVERNANCE
    # ------------------------------------------------------------------
    ax.text(
        0.5,
        1.78,
        "4 · ORCHESTRATION, ENGINEERING & GOVERNANCE",
        color=PALETTE["muted"],
        fontsize=9.2,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    foot_y = 0.28
    foot_h = 1.32

    # Left card: Orchestration & Engineering
    draw_box(ax, 0.50, foot_y, 7.25, foot_h, fc=PALETTE["surface_alt"], ec=PALETTE["coral"], lw=1.8)
    ax.text(
        0.76,
        foot_y + 1.03,
        "Orchestration & Engineering",
        color=PALETTE["coral"],
        fontsize=11.5,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.text(
        0.76,
        foot_y + 0.48,
        "• Graude (Orchestrator): Hermes + Antigravity · GitHub Issues\n"
        "• Emily & Milo (Infra / DevOps): tooling, CI/CD & nightly stats",
        color=PALETTE["subtext"],
        fontsize=8.8,
        ha="left",
        va="center",
        linespacing=1.55,
        fontfamily=SANS,
    )

    # Right card: Human-Owned Scientific Governance (PR-only)
    draw_box(ax, 8.25, foot_y, 7.25, foot_h, fc="#181224", ec=PALETTE["purple"], lw=1.8)
    ax.text(
        8.51,
        foot_y + 1.03,
        "Human-Owned Scientific Governance",
        color=PALETTE["purple"],
        fontsize=11.5,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        8.25 + 7.25 - 0.76,
        foot_y + 1.03,
        1.06,
        0.26,
        "PR-ONLY",
        fc="#2a1942",
        ec=PALETTE["purple"],
        text_color=PALETTE["purple"],
        fontsize=7.5,
    )
    ax.text(
        8.51,
        foot_y + 0.48,
        "• YAML Specs: claim contract, CURIE allowlists & edge rules\n"
        "• Guardrails: claim_validator.py, CI checks & PR-Agent review",
        color=PALETTE["subtext"],
        fontsize=8.8,
        ha="left",
        va="center",
        linespacing=1.55,
        fontfamily=SANS,
    )

    outpath.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(
        outpath,
        dpi=180,
        bbox_inches="tight",
        pad_inches=0.18,
        facecolor=fig.get_facecolor(),
    )
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the nf1-swarm architecture diagram.")
    parser.add_argument(
        "--output",
        default=str(Path(__file__).parent / "architecture.png"),
        help="Output PNG path (default: docs/architecture.png).",
    )
    args = parser.parse_args()
    outpath = Path(args.output)
    build_diagram(outpath)
    print(outpath)


if __name__ == "__main__":
    main()
