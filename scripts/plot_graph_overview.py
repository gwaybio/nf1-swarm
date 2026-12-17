#!/usr/bin/env python3
"""Generate two clean, calm README figures summarizing the nf1-swarm knowledge graph.

WHY:
  The README tracks numeric progress, while two dedicated standalone figures keep the visual
  presentation calm and legible at README width:
    1. docs/graph_hairball.png    — biological entity network (typed Biolink summary + seed edges)
    2. docs/graph_composition.png — node counts by ontology label and typed edges by predicate

WHAT:
  * Reuses compute_graph_stats() from scripts/update_stats.py (zero database dependency).
  * Uses a restrained, desaturated scientific palette on a clean white canvas with no figure
    titles or subtitles (README captions provide context).
  * Labels only the top ~9 highest-degree named biological hubs with large, crisp, non-overlapping
    labels and a compact bottom legend.

USAGE:
  uv run --extra docs python scripts/plot_graph_overview.py \\
      --hairball-output docs/graph_hairball.png \\
      --composition-output docs/graph_composition.png
"""
from __future__ import annotations

import argparse
import importlib.util
import math
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import networkx as nx
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HAIRBALL = ROOT / "docs" / "graph_hairball.png"
DEFAULT_COMPOSITION = ROOT / "docs" / "graph_composition.png"

# Calm, muted scientific palette (desaturated Nordic/editorial tones)
LABEL_COLORS: dict[str, str] = {
    "Gene": "#5B7C99",          # muted slate blue
    "Protein": "#8B7AA8",       # dusty lavender
    "Disease": "#C46D6D",       # dusty coral / terracotta
    "Phenotype": "#D49A6A",     # warm muted ochre
    "Drug": "#6B9B8A",          # muted sage
    "Pathway": "#6E9BAA",       # soft steel teal
    "Mutation": "#B57C94",      # muted mauve
    "CellLine": "#8FA373",      # soft moss
    "AnimalModel": "#BFA26B",   # warm sand
    "ClinicalTrial": "#7B86A8", # muted periwinkle
    "Dataset": "#6A8E8A",       # muted pine
    "Claim": "#64748B",         # cool slate gray
    "Publication": "#94A3B8",   # soft silver gray
}
DEFAULT_COLOR = "#8C98A9"
EDGE_BAR_COLOR = "#64829E"


def _load_update_stats():
    p = Path(__file__).resolve().parent / "update_stats.py"
    spec = importlib.util.spec_from_file_location("nf1_update_stats_plot", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _short_name(ident: str, names: dict[str, str], max_len: int = 24) -> str:
    raw = names.get(ident) or ident
    # Clean compact capitalization for long lowercase phenotype/disease strings
    if raw.lower() == "malignant peripheral nerve sheath tumor":
        return "MPNST"
    if len(raw) <= max_len:
        return raw
    return raw[: max_len - 1].rstrip() + "…"


def _is_curie_fallback(ident: str, names: dict[str, str]) -> bool:
    return ident not in names or not names[ident]


def build_bio_network(gstats: dict) -> nx.Graph:
    """Build an undirected biological entity network aggregated across typed biological edges."""
    G = nx.Graph()
    entities = gstats["entities"]
    names = gstats["names"]

    edge_acc: dict[tuple[str, str], dict] = {}
    node_claims: dict[str, int] = defaultdict(int)

    for e in gstats["bio_edges"]:
        s, o = e["subject"], e["object"]
        if s == o:
            continue
        n_claims = max(1, len(e.get("claim_ids") or []))
        node_claims[s] += n_claims
        node_claims[o] += n_claims
        pair = (s, o) if s < o else (o, s)
        acc = edge_acc.setdefault(pair, {"claims": 0, "has_neg": False, "has_pos": False})
        acc["claims"] += n_claims
        if e.get("polarity") == "negative":
            acc["has_neg"] = True
        else:
            acc["has_pos"] = True

    for (u, v), acc in sorted(edge_acc.items()):
        for nid in (u, v):
            if nid not in G:
                G.add_node(
                    nid,
                    label=entities.get(nid, "Entity"),
                    display_name=_short_name(nid, names),
                    is_named=not _is_curie_fallback(nid, names),
                    claim_support=node_claims[nid],
                )
        G.add_edge(
            u,
            v,
            weight=1.0 + 0.35 * math.log1p(acc["claims"]),
            claims=acc["claims"],
            neg_only=acc["has_neg"] and not acc["has_pos"],
        )
    return G


def compute_layout(G: nx.Graph, seed: int = 42) -> dict[str, np.ndarray]:
    """Deterministic spring layout for the main component + tidy outer arc for small components."""
    if len(G) == 0:
        return {}

    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    pos: dict[str, np.ndarray] = {}

    main_nodes = sorted(comps[0])
    H_main = G.subgraph(main_nodes)
    k_val = 1.65 / math.sqrt(max(len(H_main), 1))
    main_pos = nx.spring_layout(H_main, seed=seed, k=k_val, iterations=180, weight="weight")

    coords = np.array([main_pos[n] for n in main_nodes], dtype=float)
    coords -= coords.mean(axis=0)
    max_r = max(float(np.abs(coords).max()), 1e-6)
    coords /= max_r
    for n, xy in zip(main_nodes, coords):
        pos[n] = xy

    satellites = comps[1:]
    if satellites:
        n_sat = len(satellites)
        for idx, comp in enumerate(satellites):
            sub_nodes = sorted(comp)
            angle = -math.pi * 0.85 + (math.pi * 0.70) * ((idx + 0.5) / max(n_sat, 1))
            radius = 1.16 + 0.05 * (idx % 2)
            cx, cy = radius * math.cos(angle), radius * math.sin(angle)
            if len(sub_nodes) == 1:
                pos[sub_nodes[0]] = np.array([cx, cy])
            else:
                H_sub = G.subgraph(sub_nodes)
                sub_pos = nx.spring_layout(H_sub, seed=seed + idx + 1, iterations=60)
                sc = np.array([sub_pos[n] for n in sub_nodes], dtype=float)
                sc -= sc.mean(axis=0)
                sr = max(float(np.abs(sc).max()), 1e-6)
                scale = min(0.085, 0.028 * math.sqrt(len(sub_nodes)))
                sc = sc / sr * scale
                for n, xy in zip(sub_nodes, sc):
                    pos[n] = np.array([cx + xy[0], cy + xy[1]])

    return pos


def _place_labels_no_overlap(
    anchors: list[tuple[str, float, float, str]],
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> list[tuple[str, float, float, float, float, str]]:
    """Strong iterative bounding-box repulsion for large, cleanly separated hub labels."""
    if not anchors:
        return []

    x_span = xlim[1] - xlim[0]
    y_span = ylim[1] - ylim[0]

    items = []
    for text, ax, ay, color in anchors:
        ang = math.atan2(ay, ax) if (abs(ax) > 1e-4 or abs(ay) > 1e-4) else 0.7
        lx = ax + 0.085 * x_span * math.cos(ang)
        ly = ay + 0.085 * y_span * math.sin(ang)
        # Generous footprint for 11.5pt bold pills
        hw = (0.0115 * len(text) + 0.032) * x_span
        hh = 0.042 * y_span
        items.append([text, ax, ay, lx, ly, hw, hh, color])

    for _ in range(220):
        moved = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                dx = items[i][3] - items[j][3]
                dy = items[i][4] - items[j][4]
                min_dx = items[i][5] + items[j][5] + 0.015 * x_span
                min_dy = items[i][6] + items[j][6] + 0.018 * y_span
                if abs(dx) < min_dx and abs(dy) < min_dy:
                    moved = True
                    ox = (min_dx - abs(dx)) * 0.55
                    oy = (min_dy - abs(dy)) * 0.55
                    sx = 1.0 if dx >= 0 else -1.0
                    sy = 1.0 if dy >= 0 else -1.0
                    if ox < oy:
                        items[i][3] += sx * ox
                        items[j][3] -= sx * ox
                    else:
                        items[i][4] += sy * oy
                        items[j][4] -= sy * oy
        for it in items:
            it[3] += (it[1] - it[3]) * 0.012
            it[4] += (it[2] - it[4]) * 0.012
            it[3] = min(max(it[3], xlim[0] + it[5] + 0.015 * x_span), xlim[1] - it[5] - 0.015 * x_span)
            it[4] = min(max(it[4], ylim[0] + it[6] + 0.015 * y_span), ylim[1] - it[6] - 0.015 * y_span)
        if not moved:
            break

    return [(it[0], it[1], it[2], it[3], it[4], it[7]) for it in items]


def render_hairball(
    gstats: dict,
    output: Path,
    *,
    max_labels: int = 9,
    seed: int = 42,
    dpi: int = 200,
) -> dict:
    """Render standalone calm biological entity network (no title or subtitle)."""
    G = build_bio_network(gstats)
    pos = compute_layout(G, seed=seed)

    fig, ax = plt.subplots(figsize=(11.5, 8.2), facecolor="white")
    ax.set_facecolor("white")
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    if len(G) > 0:
        # Very light, subtle edges so nodes and hubs stay calm
        for u, v, d in G.edges(data=True):
            x0, y0 = pos[u]
            x1, y1 = pos[v]
            lw = 0.55 + 0.40 * math.log1p(d["claims"])
            if d["neg_only"]:
                ax.plot([x0, x1], [y0, y1], color="#C46D6D", alpha=0.38, lw=lw, ls="--", zorder=1)
            else:
                ax.plot([x0, x1], [y0, y1], color="#CBD5E1", alpha=0.52, lw=lw, zorder=1)

        nodes_sorted = sorted(
            G.nodes(),
            key=lambda n: (G.degree(n), G.nodes[n]["claim_support"]),
        )
        xs = [pos[n][0] for n in nodes_sorted]
        ys = [pos[n][1] for n in nodes_sorted]
        colors = [LABEL_COLORS.get(G.nodes[n]["label"], DEFAULT_COLOR) for n in nodes_sorted]
        sizes = [
            26.0 + 36.0 * math.sqrt(G.degree(n)) + 5.0 * math.sqrt(G.nodes[n]["claim_support"])
            for n in nodes_sorted
        ]
        ax.scatter(xs, ys, s=sizes, c=colors, edgecolors="white", linewidths=0.8, alpha=0.88, zorder=3)

        pad = 0.22
        xmin, xmax = min(xs) - pad, max(xs) + pad
        ymin, ymax = min(ys) - pad, max(ys) + pad
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)

        # Label only the top ~9 highest-degree named hubs (deduplicated) for effortless readability
        ranked = sorted(
            G.nodes(),
            key=lambda n: (G.nodes[n]["is_named"], G.degree(n) * 2.0 + math.sqrt(G.nodes[n]["claim_support"])),
            reverse=True,
        )
        hub_candidates: list[str] = []
        seen_display: set[str] = set()
        for n in ranked:
            disp = G.nodes[n]["display_name"].lower()
            if disp in seen_display:
                continue
            seen_display.add(disp)
            hub_candidates.append(n)
            if len(hub_candidates) >= max_labels:
                break

        anchors = [
            (
                G.nodes[n]["display_name"],
                float(pos[n][0]),
                float(pos[n][1]),
                LABEL_COLORS.get(G.nodes[n]["label"], DEFAULT_COLOR),
            )
            for n in hub_candidates
        ]
        placed = _place_labels_no_overlap(anchors, (xmin, xmax), (ymin, ymax))
        for text, ax_x, ax_y, lx, ly, col in placed:
            ax.annotate(
                text,
                xy=(ax_x, ax_y),
                xytext=(lx, ly),
                fontsize=11.5,
                fontweight="bold",
                color="#1E293B",
                ha="center",
                va="center",
                bbox=dict(boxstyle="round,pad=0.30", facecolor="white", edgecolor=col, alpha=0.94, lw=1.1),
                arrowprops=dict(arrowstyle="-", color="#94A3B8", lw=0.9, shrinkA=3, shrinkB=4),
                zorder=5,
            )

        # Compact single-row bottom legend
        net_label_counts: dict[str, int] = defaultdict(int)
        for n in G.nodes():
            net_label_counts[G.nodes[n]["label"]] += 1
        legend_items = [
            Line2D(
                [0], [0], marker="o", color="w",
                markerfacecolor=LABEL_COLORS.get(lbl, DEFAULT_COLOR),
                markeredgecolor="white", markersize=8.5,
                label=f"{lbl} ({cnt})",
            )
            for lbl, cnt in sorted(net_label_counts.items(), key=lambda kv: -kv[1])
        ]
        ax.legend(
            handles=legend_items,
            loc="lower center",
            bbox_to_anchor=(0.5, -0.055),
            frameon=False,
            fontsize=10.2,
            ncol=min(len(legend_items), 6),
            columnspacing=1.2,
            handletextpad=0.4,
        )

    fig.subplots_adjust(left=0.02, right=0.98, top=0.98, bottom=0.08)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=dpi, facecolor="white")
    plt.close(fig)
    return {
        "output": output,
        "network_nodes": len(G),
        "network_edges": G.number_of_edges(),
    }


def render_composition(
    gstats: dict,
    output: Path,
    *,
    dpi: int = 200,
) -> dict:
    """Render standalone Nodes-by-Label and Typed-Edges-by-Predicate horizontal bar charts (no title/subtitle)."""
    fig, (ax_nodes, ax_edges) = plt.subplots(
        1, 2, figsize=(14.5, 5.4), facecolor="white", gridspec_kw={"width_ratios": [1.0, 1.15], "wspace": 0.44}
    )

    # Left: Nodes by label (log scale)
    node_items = sorted(gstats["nodes_by_label"].items(), key=lambda kv: kv[1])
    n_labels = [k for k, _ in node_items]
    n_vals = [v for _, v in node_items]
    n_colors = [LABEL_COLORS.get(k, DEFAULT_COLOR) for k in n_labels]

    bars_n = ax_nodes.barh(n_labels, n_vals, color=n_colors, height=0.66, alpha=0.88, edgecolor="none")
    ax_nodes.set_xscale("log")
    max_n = max(n_vals) if n_vals else 10
    ax_nodes.set_xlim(0.8, max_n * 4.5)
    ax_nodes.set_xlabel("Nodes (log scale)", fontsize=10.2, color="#334155", labelpad=6)
    ax_nodes.grid(axis="x", linestyle="--", alpha=0.30, color="#94A3B8")
    ax_nodes.set_axisbelow(True)
    ax_nodes.spines["top"].set_visible(False)
    ax_nodes.spines["right"].set_visible(False)
    ax_nodes.spines["left"].set_color("#CBD5E1")
    ax_nodes.spines["bottom"].set_color("#CBD5E1")
    ax_nodes.tick_params(axis="both", labelsize=9.6, colors="#1E293B")
    for bar, val in zip(bars_n, n_vals):
        ax_nodes.text(
            val * 1.16,
            bar.get_y() + bar.get_height() / 2,
            f"{val:,}",
            va="center",
            ha="left",
            fontsize=9.2,
            color="#334155",
        )

    # Right: Typed biological edges by predicate
    edge_items = sorted(gstats["edges_by_predicate"].items(), key=lambda kv: kv[1])
    e_labels = [k for k, _ in edge_items]
    e_vals = [v for _, v in edge_items]

    bars_e = ax_edges.barh(e_labels, e_vals, color=EDGE_BAR_COLOR, height=0.66, alpha=0.86, edgecolor="none")
    max_e = max(e_vals) if e_vals else 10
    ax_edges.set_xlim(0, max_e * 1.20)
    ax_edges.set_xlabel("Typed biological edges", fontsize=10.2, color="#334155", labelpad=6)
    ax_edges.grid(axis="x", linestyle="--", alpha=0.30, color="#94A3B8")
    ax_edges.set_axisbelow(True)
    ax_edges.spines["top"].set_visible(False)
    ax_edges.spines["right"].set_visible(False)
    ax_edges.spines["left"].set_color("#CBD5E1")
    ax_edges.spines["bottom"].set_color("#CBD5E1")
    ax_edges.tick_params(axis="y", labelsize=8.8, colors="#1E293B")
    ax_edges.tick_params(axis="x", labelsize=9.6, colors="#1E293B")
    for bar, val in zip(bars_e, e_vals):
        ax_edges.text(
            val + max_e * 0.018,
            bar.get_y() + bar.get_height() / 2,
            f"{val:,}",
            va="center",
            ha="left",
            fontsize=9.2,
            color="#334155",
        )

    fig.subplots_adjust(left=0.09, right=0.98, top=0.96, bottom=0.13)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=dpi, facecolor="white")
    plt.close(fig)
    return {
        "output": output,
        "total_nodes": gstats["total_nodes"],
        "typed_biological_edges": gstats["typed_biological_edges"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--hairball-output", type=Path, default=DEFAULT_HAIRBALL, help=f"Hairball PNG path (default: {DEFAULT_HAIRBALL})")
    ap.add_argument("--composition-output", type=Path, default=DEFAULT_COMPOSITION, help=f"Composition PNG path (default: {DEFAULT_COMPOSITION})")
    ap.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: repo root)")
    ap.add_argument("--max-labels", type=int, default=9, help="Maximum hub labels to place on the hairball network")
    ap.add_argument("--seed", type=int, default=42, help="Random seed for deterministic layout")
    ap.add_argument("--dpi", type=int, default=200, help="Output DPI")
    a = ap.parse_args(argv)

    us = _load_update_stats()
    gstats = us.compute_graph_stats(a.root)
    hb = render_hairball(gstats, a.hairball_output, max_labels=a.max_labels, seed=a.seed, dpi=a.dpi)
    cp = render_composition(gstats, a.composition_output, dpi=a.dpi)
    print(
        f"Hairball saved -> {hb['output']} ({hb['network_nodes']} entities, {hb['network_edges']} pairs)\n"
        f"Composition saved -> {cp['output']} ({cp['total_nodes']} nodes, {cp['typed_biological_edges']} typed edges)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
