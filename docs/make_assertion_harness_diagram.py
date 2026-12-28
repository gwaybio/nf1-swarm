#!/usr/bin/env python3
"""Generate the Assertion Harness & Claim-to-Assertion diagram (docs/assertion_harness.png).

Matches the visual language of docs/make_architecture_diagram.py.

Regenerate:
    uv run --extra docs python docs/make_assertion_harness_diagram.py --output docs/assertion_harness.png
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch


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
    if len(points) < 2:
        return
    if len(points) > 2:
        xs = [p[0] for p in points[:-1]]
        ys = [p[1] for p in points[:-1]]
        ax.plot(
            xs,
            ys,
            color=color,
            lw=lw,
            ls=ls,
            alpha=alpha,
            solid_capstyle="round",
            solid_joinstyle="round",
            zorder=zorder,
        )
    draw_arrow(
        ax,
        points[-2][0],
        points[-2][1],
        points[-1][0],
        points[-1][1],
        color=color,
        lw=lw,
        ls=ls,
        alpha=alpha,
        scale=scale,
        zorder=zorder,
    )


def draw_step_badge(
    ax: plt.Axes,
    cx: float,
    cy: float,
    num: str,
    color: str,
    zorder: int = 7,
) -> None:
    circle = plt.Circle(
        (cx, cy),
        0.16,
        facecolor=color,
        edgecolor=PALETTE["bg"],
        linewidth=1.4,
        zorder=zorder,
    )
    ax.add_patch(circle)
    ax.text(
        cx,
        cy,
        num,
        color=PALETTE["bg"],
        fontsize=8.5,
        fontweight="bold",
        ha="center",
        va="center",
        fontfamily=SANS,
        zorder=zorder + 1,
    )


def draw_diagram(output_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(16, 10.4), dpi=200)
    fig.patch.set_facecolor(PALETTE["bg"])
    ax.set_facecolor(PALETTE["bg"])
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 10.4)
    ax.axis("off")

    # ------------------------------------------------------------------
    # HEADER
    # ------------------------------------------------------------------
    ax.text(
        0.7,
        9.92,
        "nf1-swarm — Assertion Harness & Claim-to-Assertion Compilation",
        color=PALETTE["text"],
        fontsize=19.5,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.text(
        0.7,
        9.50,
        "Exons (atomic accepted Claims) spliced into auditable Transcripts (curated Assertions) under a deterministic spine",
        color=PALETTE["muted"],
        fontsize=10.3,
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.plot([0.7, 15.3], [9.25, 9.25], color=PALETTE["border"], lw=0.9)

    # ------------------------------------------------------------------
    # BAND 1: QUESTION INTAKE & PINNED ACCEPTED CLAIMS
    # ------------------------------------------------------------------
    ax.text(
        0.7,
        9.01,
        "1 · QUESTION INTAKE & PINNED ACCEPTED CLAIMS",
        color=PALETTE["muted"],
        fontsize=8.4,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    # Left card: Question Intake
    draw_box(ax, 0.7, 7.62, 7.05, 1.22, fc=PALETTE["surface"], ec=PALETTE["blue"], lw=1.8)
    ax.text(
        0.95,
        8.58,
        "Question Intake (Dual Channel)",
        color=PALETTE["blue"],
        fontsize=11.0,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        6.68,
        8.58,
        1.78,
        0.27,
        "0 API CALLS (BULK)",
        fc="#172438",
        ec=PALETTE["blue"],
        text_color=PALETTE["blue"],
        fontsize=6.7,
    )
    q_lines = [
        "• Git-native backlog (questions/backlog.jsonl): Discussion-mined H7b & constitutive waves",
        "• [QUESTION] GitHub issues: human PI, researchers & NF1-Craft player queries",
        "• Schema-validated raw intake (questions/schema.json) — zero deletions, full provenance",
    ]
    for i, line in enumerate(q_lines):
        ax.text(
            0.95,
            8.27 - i * 0.23,
            line,
            color=PALETTE["subtext"],
            fontsize=8.3,
            ha="left",
            va="center",
            fontfamily=SANS,
        )

    # Right card: Pinned Accepted Claims ("Exons")
    draw_box(ax, 8.25, 7.62, 7.05, 1.22, fc=PALETTE["surface"], ec=PALETTE["cyan"], lw=1.8)
    ax.text(
        8.50,
        8.58,
        'Pinned Accepted Claims ("Exons")',
        color=PALETTE["cyan"],
        fontsize=11.0,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        14.15,
        8.58,
        1.92,
        0.27,
        "CORPUS_COMMIT SHA",
        fc="#10292d",
        ec=PALETTE["cyan"],
        text_color=PALETTE["cyan"],
        fontsize=6.7,
    )
    c_lines = [
        "• Reads strictly claims/accepted/C####+.json at pinned git SHA (never pending/rejected)",
        "• Grounded paper-diverse RRF search (H8: group_claims.py search) + evidence_packet.py",
        "• Never cites other Assertions as evidence — provenance always bottoms out in Claims",
    ]
    for i, line in enumerate(c_lines):
        ax.text(
            8.50,
            8.27 - i * 0.23,
            line,
            color=PALETTE["subtext"],
            fontsize=7.9,
            ha="left",
            va="center",
            fontfamily=SANS,
        )

    # ------------------------------------------------------------------
    # BAND 2: ASSERTION DERIVATION & ADVERSARIAL CURATION LOOP
    # ------------------------------------------------------------------
    draw_box(
        ax,
        0.55,
        4.10,
        14.90,
        3.08,
        fc=PALETTE["band"],
        ec=PALETTE["border"],
        lw=1.2,
        radius=0.20,
        zorder=1,
    )
    ax.text(
        0.78,
        6.97,
        "2 · ASSERTION PIPELINE",
        color=PALETTE["muted"],
        fontsize=8.4,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    ax.text(
        15.20,
        6.97,
        "Otto Question QC  ·  Primary + counter_search  ·  Independent curation  ·  Software-owned IDs",
        color=PALETTE["muted"],
        fontsize=8.0,
        ha="right",
        va="center",
        fontfamily=SANS,
    )

    # Arrows from Band 1 into Band 2:
    # - Question Intake (raw) -> Otto (Card 1), clearing "2 · ASSERTION PIPELINE"
    # - Pinned Accepted Claims ("Exons") -> Stan (Card 2)
    draw_polyline_arrow(
        ax,
        [(2.95, 7.62), (2.95, 6.66)],
        color=PALETTE["blue"],
        lw=2.0,
    )
    ax.text(
        3.07,
        7.36,
        "raw",
        color=PALETTE["blue"],
        fontsize=7.3,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=MONO,
    )
    draw_polyline_arrow(
        ax,
        [(10.2, 7.62), (10.2, 7.36), (5.03, 7.36), (5.03, 6.66)],
        color=PALETTE["cyan"],
        lw=2.0,
    )

    cards = [
        {
            "num": "1",
            "name": "Otto",
            "role": "Question QC",
            "color": PALETTE["blue"],
            "ls": "-",
            "top_badge": None,
            "lines": [
                "Curates raw → ready /",
                "merged / dropped; grounds",
                "CURIEs, de-compounds &",
                "scores corpus readiness",
            ],
            "pill": "score-readiness",
            "pill_bg": "#172438",
        },
        {
            "num": "2",
            "name": "Stan",
            "role": "Synthesize",
            "color": PALETTE["gold"],
            "ls": "-",
            "top_badge": None,
            "lines": [
                "Runs H8 RRF search +",
                "distinct adversarial",
                "counter_search; drafts",
                "conclusion, scope & verdict",
            ],
            "pill": "pending_<hex>.json",
            "pill_bg": "#272010",
        },
        {
            "num": "3",
            "name": "H2 Spine",
            "role": "Validate",
            "color": PALETTE["purple"],
            "ls": "-",
            "top_badge": None,
            "lines": [
                "assertion_validator.py",
                "checks corpus_commit,",
                "PMID anti-fabrication &",
                "no confidence_score",
            ],
            "pill": "pre-commit + CI",
            "pill_bg": "#211934",
        },
        {
            "num": "4",
            "name": "Archie",
            "role": "H9 Premise Audit",
            "color": PALETTE["amber"],
            "ls": "--",
            "top_badge": "IF PREMISE DISPUTED",
            "lines": [
                "Authenticates disputed",
                "source quotes, tables &",
                "numbers in cited claims",
                "against raw papers",
            ],
            "pill": "premise check",
            "pill_bg": "#2c1d10",
        },
        {
            "num": "5",
            "name": "Agnes",
            "role": "PI Curate",
            "color": PALETTE["green"],
            "ls": "-",
            "top_badge": None,
            "lines": [
                "Judges logical support,",
                "scope, study count &",
                "verdict; assigns A####",
                "or AR#### (or returns)",
            ],
            "pill": "reserve_assertion_id",
            "pill_bg": "#112819",
        },
    ]

    card_w = 2.56
    card_h = 2.04
    card_y = 4.62
    xs = [0.78, 3.75, 6.72, 9.69, 12.66]

    for idx, (cx0, c) in enumerate(zip(xs, cards)):
        draw_box(
            ax,
            cx0,
            card_y,
            card_w,
            card_h,
            fc=PALETTE["surface"],
            ec=c["color"],
            lw=1.9,
            ls=c["ls"],
            radius=0.16,
            zorder=3,
        )
        if c["top_badge"]:
            draw_pill(
                ax,
                cx0 + card_w / 2,
                card_y + card_h,
                1.95,
                0.24,
                c["top_badge"],
                fc=PALETTE["bg"],
                ec=c["color"],
                text_color=c["color"],
                fontsize=6.5,
                zorder=8,
            )

        draw_step_badge(ax, cx0 + 0.30, card_y + card_h - 0.38, c["num"], c["color"])
        ax.text(
            cx0 + 0.56,
            card_y + card_h - 0.30,
            c["name"],
            color=PALETTE["text"],
            fontsize=11.0,
            fontweight="bold",
            ha="left",
            va="center",
            fontfamily=SANS,
            zorder=6,
        )
        ax.text(
            cx0 + 0.56,
            card_y + card_h - 0.56,
            c["role"],
            color=c["color"],
            fontsize=8.2,
            fontweight="bold",
            ha="left",
            va="center",
            fontfamily=SANS,
            zorder=6,
        )

        for li, line in enumerate(c["lines"]):
            ax.text(
                cx0 + card_w / 2,
                card_y + 1.18 - li * 0.21,
                line,
                color=PALETTE["subtext"],
                fontsize=7.5,
                ha="center",
                va="center",
                fontfamily=SANS,
                zorder=6,
            )

        draw_pill(
            ax,
            cx0 + card_w / 2,
            card_y + 0.25,
            2.16,
            0.28,
            c["pill"],
            fc=c["pill_bg"],
            ec=PALETTE["border"],
            text_color=c["color"],
            fontsize=7.0,
            font=MONO,
            zorder=6,
        )

        # Forward arrows between cards
        if idx < len(cards) - 1:
            draw_arrow(
                ax,
                cx0 + card_w + 0.05,
                card_y + card_h / 2,
                xs[idx + 1] - 0.05,
                card_y + card_h / 2,
                color=PALETTE["muted"],
                lw=2.0,
            )
            if idx == 0:
                ax.text(
                    (cx0 + card_w + xs[idx + 1]) / 2,
                    card_y + card_h / 2 + 0.16,
                    "ready",
                    color=PALETTE["blue"],
                    fontsize=6.6,
                    fontweight="bold",
                    ha="center",
                    va="bottom",
                    fontfamily=MONO,
                    zorder=7,
                )

    # Return loop arrow: Agnes -> Stan (for revisions)
    draw_polyline_arrow(
        ax,
        [
            (xs[4] + card_w * 0.35, card_y),
            (xs[4] + card_w * 0.35, 4.30),
            (xs[1] + card_w * 0.50, 4.30),
            (xs[1] + card_w * 0.50, card_y),
        ],
        color=PALETTE["gold"],
        lw=1.7,
        ls="--",
    )
    ax.text(
        9.30,
        4.39,
        "returned for recalibration / revision  (same pending_<hex> · logged in curation_history)",
        color=PALETTE["gold"],
        fontsize=7.8,
        fontweight="bold",
        ha="center",
        va="bottom",
        fontfamily=SANS,
    )

    # ------------------------------------------------------------------
    # BAND 3: STORAGE, GRAPH COMPILATION & INTERACTIVE MCP
    # ------------------------------------------------------------------
    ax.text(
        0.7,
        3.70,
        "3 · PERSISTENCE, GRAPH COMPILATION & INTERACTIVE ACCESS",
        color=PALETTE["muted"],
        fontsize=8.4,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    # Arrow from Agnes down to Git JSON Assertions (clears Band 3 header completely)
    draw_polyline_arrow(
        ax,
        [(xs[4] + card_w * 0.72, card_y), (xs[4] + card_w * 0.72, 3.92), (6.65, 3.92), (6.65, 3.54)],
        color=PALETTE["purple"],
        lw=2.0,
    )
    ax.text(
        10.25,
        3.97,
        "curated Assertions (A#### / AR####)",
        color=PALETTE["purple"],
        fontsize=8.0,
        fontweight="bold",
        ha="center",
        va="bottom",
        fontfamily=SANS,
    )

    # Left card: Git JSON Assertions
    draw_box(ax, 0.7, 1.98, 6.45, 1.54, fc=PALETTE["surface"], ec=PALETTE["purple"], lw=1.8)
    ax.text(
        0.95,
        3.25,
        "Git JSON Assertions  (assertions/)",
        color=PALETTE["purple"],
        fontsize=10.8,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        6.12,
        3.25,
        1.72,
        0.27,
        "SOURCE OF TRUTH",
        fc="#211934",
        ec=PALETTE["purple"],
        text_color=PALETTE["purple"],
        fontsize=6.7,
    )
    a_lines = [
        "• Folders: pending/ · accepted/ (A####.json) · rejected/ (AR####.json)",
        "• Accepted verdict: insufficient gaps live in accepted/ clearly labeled",
        "• Full curation_history + pinned corpus_commit + search logs",
        "• Governed by assertions/schema.json & assertion_contract.yaml (PR)",
    ]
    for i, line in enumerate(a_lines):
        ax.text(
            0.95,
            2.92 - i * 0.24,
            line,
            color=PALETTE["subtext"],
            fontsize=8.0,
            ha="left",
            va="center",
            fontfamily=SANS,
        )

    # Center arrow: JSON -> Compiled Graph
    draw_arrow(ax, 7.20, 2.75, 8.78, 2.75, color=PALETTE["green"], lw=2.3, scale=15)
    ax.text(
        7.99,
        3.03,
        "assertion_graph.py\nbuild_ladybug.py\nbuild_graph.py",
        color=PALETTE["green"],
        fontsize=7.3,
        fontweight="bold",
        ha="center",
        va="center",
        fontfamily=MONO,
    )
    ax.text(
        7.99,
        2.48,
        "deterministic\ncompilation",
        color=PALETTE["muted"],
        fontsize=7.4,
        ha="center",
        va="center",
        fontfamily=SANS,
    )

    # Right card: Graph Links & Interactive MCP
    draw_box(ax, 8.85, 1.98, 6.45, 1.54, fc=PALETTE["surface"], ec=PALETTE["green"], lw=1.8)
    ax.text(
        9.10,
        3.25,
        "Graph & Interactive MCP Oracle",
        color=PALETTE["green"],
        fontsize=10.8,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    draw_pill(
        ax,
        14.26,
        3.25,
        1.74,
        0.27,
        "REBUILT FROM JSON",
        fc="#112819",
        ec=PALETTE["green"],
        text_color=PALETTE["green"],
        fontsize=6.7,
    )
    g_lines = [
        "• (:Assertion)-[:CITES_CLAIM {role, contribution}]->(:Claim) (no triple links)",
        "• (:Assertion)-[:SUPERSEDES]->(:Assertion) lineage when verdicts evolve",
        "• Compiled into embedded LadybugDB (.lbug, zero Docker)",
        "• Interactive MCP (mcp_oracle.py): 5 Assertion/RRF tools (CLI for batch)",
    ]
    for i, line in enumerate(g_lines):
        ax.text(
            9.10,
            2.92 - i * 0.24,
            line,
            color=PALETTE["subtext"],
            fontsize=7.9,
            ha="left",
            va="center",
            fontfamily=SANS,
        )

    # ------------------------------------------------------------------
    # BAND 4: CLAIMS VS ASSERTIONS HARNESS COMPARISON
    # ------------------------------------------------------------------
    ax.text(
        0.7,
        1.75,
        "4 · HOW ASSERTIONS ARE HARNESSED UNIQUELY VS. CLAIMS",
        color=PALETTE["muted"],
        fontsize=8.4,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )

    # Left comparison card: Claims
    draw_box(ax, 0.7, 0.42, 7.05, 1.15, fc=PALETTE["surface_alt"], ec=PALETTE["blue"], lw=1.5)
    ax.text(
        0.95,
        1.32,
        'Claim Harness  ("Exons" — Per-Paper Evidence)',
        color=PALETTE["blue"],
        fontsize=10.2,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    cl_lines = [
        "• Unit: 1 paper → N atomic claims  (Dirk → Otto → [Archie] → Rey)",
        "• Proof: verbatim source_quote, ECO evidence_type, strength (1–5), Biolink triple",
        "• Grounding: external ontologies (RTX-KG2, HPO, MONDO, HGNC, Cellosaurus)",
    ]
    for i, line in enumerate(cl_lines):
        ax.text(
            0.95,
            1.02 - i * 0.22,
            line,
            color=PALETTE["subtext"],
            fontsize=8.1,
            ha="left",
            va="center",
            fontfamily=SANS,
        )

    # Right comparison card: Assertions
    draw_box(ax, 8.25, 0.42, 7.05, 1.15, fc=PALETTE["surface_alt"], ec=PALETTE["gold"], lw=1.5)
    ax.text(
        8.50,
        1.32,
        'Assertion Harness  ("Transcripts" — Cross-Paper Synthesis)',
        color=PALETTE["gold"],
        fontsize=10.2,
        fontweight="bold",
        ha="left",
        va="center",
        fontfamily=SANS,
    )
    as_lines = [
        "• Unit: 1 question × N accepted claims  (Otto QC → Stan → H2 Spine → [Archie H9] → Agnes)",
        "• Proof: pinned corpus_commit, primary + counter_search, categorical verdict (no score)",
        "• Grounding: internal accepted claims only — re-derivable & traceable to every paper",
    ]
    for i, line in enumerate(as_lines):
        ax.text(
            8.50,
            1.02 - i * 0.22,
            line,
            color=PALETTE["subtext"],
            fontsize=8.1,
            ha="left",
            va="center",
            fontfamily=SANS,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor=PALETTE["bg"])
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate docs/assertion_harness.png")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "assertion_harness.png",
        help="Output PNG path",
    )
    args = parser.parse_args()
    draw_diagram(args.output)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
