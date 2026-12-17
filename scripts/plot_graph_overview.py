#!/usr/bin/env python3
"""Generate a publication-quality two-panel overview figure of the nf1-swarm knowledge graph.

WHY:
  The README tracks numeric progress, but a knowledge graph's biological structure—how NF1 genes,
  proteins, pathways, phenotypes, diseases, and drugs connect across evidence-backed Biolink edges—
  is best understood visually. This script renders docs/graph_overview.png directly from
  claims/accepted/*.json and knowledge_graph/seeds/0*.cypher with zero database dependency.

WHAT:
  * Reuses compute_graph_stats() from scripts/update_stats.py (which delegates to build_graph.py).
  * Left panel: Force-directed network of biological entities connected by typed Biolink summary
    and seed edges (omitting Claim and Publication star nodes so the biology stays legible),
    colored by entity label, sized by degree/claim support, with top hubs labeled via deterministic
    non-overlapping placement (fixed seed=42).
  * Right panels: Clean breakdown of all knowledge graph nodes by label (log scale) and typed
    biological edges by predicate, with exact counts.

USAGE:
  uv run --extra docs python scripts/plot_graph_overview.py --output docs/graph_overview.png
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
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
import networkx as nx
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "docs" / "graph_overview.png"

LABEL_COLORS: dict[str, str] = {
    "Gene": "#2563EB",          # royal blue
    "Protein": "#7C3AED",       # violet
    "Disease": "#DC2626",       # crimson
    "Phenotype": "#EA580C",     # orange
    "Drug": "#059669",          # emerald
    "Pathway": "#0891B2",       # cyan/teal
    "Mutation": "#DB2777",      # magenta
    "CellLine": "#65A30D",      # olive green
    "AnimalModel": "#D97706",   # amber
    "ClinicalTrial": "#4F46E5", # indigo
    "Dataset": "#0F766E",       # dark teal
    "Claim": "#475569",         # slate
    "Publication": "#94A3B8",   # light slate
}
DEFAULT_COLOR = "#64748B"


def _load_update_stats():
    p = Path(__file__).resolve().parent / "update_stats.py"
    spec = importlib.util.spec_from_file_location("nf1_update_stats_plot", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _short_name(ident: str, names: dict[str, str], max_len: int = 26) -> str:
    raw = names.get(ident) or ident
    if len(raw) <= max_len:
        return raw
    return raw[: max_len - 1].rstrip() + "…"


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
        acc = edge_acc.setdefault(pair, {"claims": 0, "has_neg": False, "has_pos": False, "preds": set()})
        acc["claims"] += n_claims
        acc["preds"].add(e["predicate"])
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
    """Deterministic spring layout for the main component + tidy rim placement for small components."""
    if len(G) == 0:
        return {}

    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    pos: dict[str, np.ndarray] = {}

    main_nodes = sorted(comps[0])
    H_main = G.subgraph(main_nodes)
    k_val = 1.65 / math.sqrt(max(len(H_main), 1))
    main_pos = nx.spring_layout(H_main, seed=seed, k=k_val, iterations=180, weight="weight")

    # Normalize main component into [-1, 1] x [-1, 1]
    coords = np.array([main_pos[n] for n in main_nodes], dtype=float)
    center = coords.mean(axis=0)
    coords -= center
    max_r = max(float(np.abs(coords).max()), 1e-6)
    coords /= max_r
    for n, xy in zip(main_nodes, coords):
        pos[n] = xy

    # Place smaller satellite components neatly along an outer arc at the bottom/right
    satellites = comps[1:]
    if satellites:
        n_sat = len(satellites)
        for idx, comp in enumerate(satellites):
            sub_nodes = sorted(comp)
            angle = -math.pi * 0.85 + (math.pi * 0.70) * ((idx + 0.5) / max(n_sat, 1))
            radius = 1.18 + 0.06 * (idx % 2)
            cx, cy = radius * math.cos(angle), radius * math.sin(angle)
            if len(sub_nodes) == 1:
                pos[sub_nodes[0]] = np.array([cx, cy])
            else:
                H_sub = G.subgraph(sub_nodes)
                sub_pos = nx.spring_layout(H_sub, seed=seed + idx + 1, iterations=60)
                sc = np.array([sub_pos[n] for n in sub_nodes], dtype=float)
                sc -= sc.mean(axis=0)
                sr = max(float(np.abs(sc).max()), 1e-6)
                scale = min(0.09, 0.03 * math.sqrt(len(sub_nodes)))
                sc = sc / sr * scale
                for n, xy in zip(sub_nodes, sc):
                    pos[n] = np.array([cx + xy[0], cy + xy[1]])

    return pos


def _place_labels_no_overlap(
    anchors: list[tuple[str, float, float, str]],
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> list[tuple[str, float, float, float, float, str]]:
    """Iteratively repel hub label boxes so no two labels overlap."""
    if not anchors:
        return []

    x_span = xlim[1] - xlim[0]
    y_span = ylim[1] - ylim[0]

    # Estimate box half-width and half-height in data coordinates
    items = []
    for text, ax, ay, color in anchors:
        # Nudge slightly outward from center initially
        ang = math.atan2(ay, ax) if (abs(ax) > 1e-4 or abs(ay) > 1e-4) else 0.7
        lx = ax + 0.045 * x_span * math.cos(ang)
        ly = ay + 0.045 * y_span * math.sin(ang)
        hw = (0.0085 * len(text) + 0.022) * x_span
        hh = 0.028 * y_span
        items.append([text, ax, ay, lx, ly, hw, hh, color])

    # Repulsion iterations
    for _ in range(140):
        moved = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                dx = items[i][3] - items[j][3]
                dy = items[i][4] - items[j][4]
                min_dx = items[i][5] + items[j][5]
                min_dy = items[i][6] + items[j][6]
                if abs(dx) < min_dx and abs(dy) < min_dy:
                    moved = True
                    ox = (min_dx - abs(dx)) * 0.52
                    oy = (min_dy - abs(dy)) * 0.52
                    sx = 1.0 if dx >= 0 else -1.0
                    sy = 1.0 if dy >= 0 else -1.0
                    # Push along the axis needing less displacement (with slight tie-break)
                    if ox < oy:
                        items[i][3] += sx * ox
                        items[j][3] -= sx * ox
                    else:
                        items[i][4] += sy * oy
                        items[j][4] -= sy * oy
        # Gentle spring back toward anchor + keep inside plot bounds
        for it in items:
            it[3] += (it[1] - it[3]) * 0.015
            it[4] += (it[2] - it[4]) * 0.015
            it[3] = min(max(it[3], xlim[0] + it[5] + 0.01 * x_span), xlim[1] - it[5] - 0.01 * x_span)
            it[4] = min(max(it[4], ylim[0] + it[6] + 0.01 * y_span), ylim[1] - it[6] - 0.01 * y_span)
        if not moved:
            break

    return [(it[0], it[1], it[2], it[3], it[4], it[7]) for it in items]


def render_graph_overview(
    gstats: dict,
    output: Path,
    *,
    max_labels: int = 16,
    seed: int = 42,
    dpi: int = 200,
) -> dict:
    """Render the two-panel knowledge graph overview figure and save to output."""
    G = build_bio_network(gstats)
    pos = compute_layout(G, seed=seed)

    fig = plt.figure(figsize=(17.0, 8.2), facecolor="white")
    gs = GridSpec(2, 2, figure=fig, width_ratios=[1.42, 1.0], height_ratios=[1.05, 1.0], wspace=0.31, hspace=0.34)

    ax_net = fig.add_subplot(gs[:, 0])
    ax_nodes = fig.add_subplot(gs[0, 1])
    ax_edges = fig.add_subplot(gs[1, 1])

    # ---- Left panel: Biological Entity Network ----
    ax_net.set_facecolor("#F8FAFC")
    for spine in ax_net.spines.values():
        spine.set_edgecolor("#E2E8F0")
        spine.set_linewidth(1.0)
    ax_net.set_xticks([])
    ax_net.set_yticks([])

    if len(G) > 0:
        # Draw edges (positive solid slate, negative-only dashed crimson)
        for u, v, d in G.edges(data=True):
            x0, y0 = pos[u]
            x1, y1 = pos[v]
            lw = 0.65 + 0.55 * math.log1p(d["claims"])
            if d["neg_only"]:
                ax_net.plot([x0, x1], [y0, y1], color="#DC2626", alpha=0.45, lw=lw, ls="--", zorder=1)
            else:
                ax_net.plot([x0, x1], [y0, y1], color="#64748B", alpha=0.28, lw=lw, zorder=1)

        # Draw nodes sorted so larger hubs appear on top
        nodes_sorted = sorted(
            G.nodes(),
            key=lambda n: (G.degree(n), G.nodes[n]["claim_support"]),
        )
        xs = [pos[n][0] for n in nodes_sorted]
        ys = [pos[n][1] for n in nodes_sorted]
        colors = [LABEL_COLORS.get(G.nodes[n]["label"], DEFAULT_COLOR) for n in nodes_sorted]
        sizes = [
            22.0 + 30.0 * math.sqrt(G.degree(n)) + 4.5 * math.sqrt(G.nodes[n]["claim_support"])
            for n in nodes_sorted
        ]
        ax_net.scatter(xs, ys, s=sizes, c=colors, edgecolors="white", linewidths=0.75, alpha=0.92, zorder=3)

        # Compute plot bounds with breathing room for labels
        pad = 0.18
        xmin, xmax = min(xs) - pad, max(xs) + pad
        ymin, ymax = min(ys) - pad, max(ys) + pad
        ax_net.set_xlim(xmin, xmax)
        ax_net.set_ylim(ymin, ymax)

        # Select top hubs by degree + claim support, deduplicating identical display names
        # (e.g. human vs. mouse Neurofibromin) so every labeled hub is distinct.
        ranked = sorted(
            G.nodes(),
            key=lambda n: (G.degree(n) * 2.0 + math.sqrt(G.nodes[n]["claim_support"])),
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
            ax_net.annotate(
                text,
                xy=(ax_x, ax_y),
                xytext=(lx, ly),
                fontsize=7.8,
                fontweight="bold",
                color="#0F172A",
                ha="center",
                va="center",
                bbox=dict(boxstyle="round,pad=0.22", facecolor="white", edgecolor=col, alpha=0.92, lw=0.9),
                arrowprops=dict(arrowstyle="-", color="#94A3B8", lw=0.75, shrinkA=2, shrinkB=3),
                zorder=5,
            )

        # Legend of entity labels present in the biological network
        net_label_counts: dict[str, int] = defaultdict(int)
        for n in G.nodes():
            net_label_counts[G.nodes[n]["label"]] += 1
        legend_items = [
            Line2D(
                [0], [0], marker="o", color="w",
                markerfacecolor=LABEL_COLORS.get(lbl, DEFAULT_COLOR),
                markeredgecolor="white", markersize=7.5,
                label=f"{lbl} ({cnt})",
            )
            for lbl, cnt in sorted(net_label_counts.items(), key=lambda kv: -kv[1])
        ]
        ax_net.legend(
            handles=legend_items,
            loc="upper left",
            frameon=True,
            facecolor="white",
            edgecolor="#CBD5E1",
            framealpha=0.94,
            fontsize=8.0,
            ncol=2 if len(legend_items) > 5 else 1,
            title="Entity Type (in network)",
            title_fontsize=8.3,
        )

    ax_net.set_title(
        f"Biological Entity Network ({len(G):,} connected entities · {gstats['typed_biological_edges']:,} typed Biolink edges)",
        fontsize=11.0,
        fontweight="bold",
        color="#0F172A",
        pad=10,
    )

    # ---- Right-top panel: Nodes by Label (log scale) ----
    node_items = sorted(gstats["nodes_by_label"].items(), key=lambda kv: kv[1])
    n_labels = [k for k, _ in node_items]
    n_vals = [v for _, v in node_items]
    n_colors = [LABEL_COLORS.get(k, DEFAULT_COLOR) for k in n_labels]

    bars_n = ax_nodes.barh(n_labels, n_vals, color=n_colors, height=0.68, alpha=0.90, edgecolor="none")
    ax_nodes.set_xscale("log")
    max_n = max(n_vals) if n_vals else 10
    ax_nodes.set_xlim(0.8, max_n * 4.5)
    ax_nodes.grid(axis="x", linestyle="--", alpha=0.35, color="#94A3B8")
    ax_nodes.set_axisbelow(True)
    ax_nodes.spines["top"].set_visible(False)
    ax_nodes.spines["right"].set_visible(False)
    ax_nodes.spines["left"].set_color("#CBD5E1")
    ax_nodes.spines["bottom"].set_color("#CBD5E1")
    ax_nodes.tick_params(axis="both", labelsize=8.5, colors="#1E293B")
    ax_nodes.set_title(
        f"All Graph Nodes by Label (total {gstats['total_nodes']:,}, log scale)",
        fontsize=10.5,
        fontweight="bold",
        color="#0F172A",
        pad=8,
    )
    for bar, val in zip(bars_n, n_vals):
        ax_nodes.text(
            val * 1.15,
            bar.get_y() + bar.get_height() / 2,
            f"{val:,}",
            va="center",
            ha="left",
            fontsize=8.2,
            fontweight="normal",
            color="#1E293B",
        )

    # ---- Right-bottom panel: Typed Biological Edges by Predicate ----
    edge_items = sorted(gstats["edges_by_predicate"].items(), key=lambda kv: kv[1])
    e_labels = [k for k, _ in edge_items]
    e_vals = [v for _, v in edge_items]

    bars_e = ax_edges.barh(e_labels, e_vals, color="#0284C7", height=0.68, alpha=0.88, edgecolor="none")
    max_e = max(e_vals) if e_vals else 10
    ax_edges.set_xlim(0, max_e * 1.22)
    ax_edges.grid(axis="x", linestyle="--", alpha=0.35, color="#94A3B8")
    ax_edges.set_axisbelow(True)
    ax_edges.spines["top"].set_visible(False)
    ax_edges.spines["right"].set_visible(False)
    ax_edges.spines["left"].set_color("#CBD5E1")
    ax_edges.spines["bottom"].set_color("#CBD5E1")
    ax_edges.tick_params(axis="y", labelsize=7.6, colors="#1E293B")
    ax_edges.tick_params(axis="x", labelsize=8.5, colors="#1E293B")
    ax_edges.set_title(
        f"Typed Biological Edges by Predicate (total {gstats['typed_biological_edges']:,})",
        fontsize=10.5,
        fontweight="bold",
        color="#0F172A",
        pad=8,
    )
    for bar, val in zip(bars_e, e_vals):
        ax_edges.text(
            val + max_e * 0.018,
            bar.get_y() + bar.get_height() / 2,
            f"{val:,}",
            va="center",
            ha="left",
            fontsize=8.2,
            fontweight="normal",
            color="#1E293B",
        )

    # ---- Figure title & subtitle ----
    fig.suptitle(
        "nf1-swarm Knowledge Graph Overview",
        fontsize=15.0,
        fontweight="bold",
        color="#0F172A",
        y=0.975,
    )
    fig.text(
        0.5,
        0.935,
        (
            f"{gstats['total_nodes']:,} nodes ({gstats['biological_entities']:,} biological entities · "
            f"{gstats['claims']:,} accepted claims · {gstats['publications']:,} publications)  |  "
            f"{gstats['total_edges']:,} edges ({gstats['typed_biological_edges']:,} typed biological edges · "
            f"{gstats['entity_links']:,} entity links)"
        ),
        ha="center",
        va="center",
        fontsize=9.6,
        color="#475569",
    )

    fig.subplots_adjust(left=0.025, right=0.975, top=0.88, bottom=0.04)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=dpi, facecolor="white")
    plt.close(fig)
    return {
        "output": output,
        "network_nodes": len(G),
        "network_edges": G.number_of_edges(),
        "total_nodes": gstats["total_nodes"],
        "total_edges": gstats["total_edges"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help=f"Output PNG path (default: {DEFAULT_OUTPUT})")
    ap.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: repo root)")
    ap.add_argument("--max-labels", type=int, default=16, help="Maximum hub labels to place on the network")
    ap.add_argument("--seed", type=int, default=42, help="Random seed for deterministic layout")
    ap.add_argument("--dpi", type=int, default=200, help="Output DPI")
    a = ap.parse_args(argv)

    us = _load_update_stats()
    gstats = us.compute_graph_stats(a.root)
    info = render_graph_overview(gstats, a.output, max_labels=a.max_labels, seed=a.seed, dpi=a.dpi)
    print(
        f"Graph overview saved -> {info['output']} "
        f"(network: {info['network_nodes']} entities, {info['network_edges']} undirected pairs; "
        f"graph: {info['total_nodes']} nodes, {info['total_edges']} edges)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
