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
  * Packs disconnected components tightly around the main component, enforces strict non-overlapping
    placement for ~8-9 crisp hub labels, and highlights 1-2 iconic NF1 example triples present in
    the graph with dark directional arrows and inline predicate pills.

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
from matplotlib.patches import FancyArrowPatch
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

# Preferred iconic NF1 triples to highlight if present in the compiled graph
PREFERRED_EXAMPLE_TRIPLES: list[tuple[str, str, str]] = [
    ("CHEBI:90227", "TREATS", "MONDO:0003304"),         # Selumetinib --[TREATS]--> Plexiform neurofibroma
    ("UniProtKB:Q04690", "INHIBITS", "GO:0070371"),     # Neurofibromin --[INHIBITS]--> ERK1 and ERK2 cascade
    ("CHEBI:88249", "INHIBITS", "GO:0070371"),          # Mirdametinib --[INHIBITS]--> ERK1 and ERK2 cascade
    ("NCBIGene:4763", "ENCODES", "UniProtKB:P21359"),   # NF1 --[ENCODES]--> Neurofibromin
]


def _load_update_stats():
    p = Path(__file__).resolve().parent / "update_stats.py"
    spec = importlib.util.spec_from_file_location("nf1_update_stats_plot", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _short_name(ident: str, names: dict[str, str], max_len: int = 24) -> str:
    raw = names.get(ident) or ident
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


def select_example_triples(gstats: dict, G: nx.Graph, max_examples: int = 2) -> list[dict]:
    """Select up to max_examples iconic positive triples actually present in gstats['bio_edges']."""
    by_key: dict[tuple[str, str, str], dict] = {}
    for e in gstats["bio_edges"]:
        if e.get("polarity", "positive") != "positive":
            continue
        if e["subject"] in G and e["object"] in G and e["subject"] != e["object"]:
            by_key[(e["subject"], e["predicate"], e["object"])] = e

    chosen: list[dict] = []
    used_preds: set[str] = set()
    for key in PREFERRED_EXAMPLE_TRIPLES:
        if key in by_key and key[1] not in used_preds:
            chosen.append(by_key[key])
            used_preds.add(key[1])
            if len(chosen) >= max_examples:
                return chosen
    return chosen


def compute_layout(G: nx.Graph, seed: int = 42) -> dict[str, np.ndarray]:
    """Deterministic spring layout for the main component with tightly packed small components."""
    if len(G) == 0:
        return {}

    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    pos: dict[str, np.ndarray] = {}

    main_nodes = sorted(comps[0])
    H_main = G.subgraph(main_nodes)
    k_val = 1.60 / math.sqrt(max(len(H_main), 1))
    main_pos = nx.spring_layout(H_main, seed=seed, k=k_val, iterations=180, weight="weight")

    coords = np.array([main_pos[n] for n in main_nodes], dtype=float)
    coords -= coords.mean(axis=0)
    # Softly compress extreme 98th-percentile tails so single leaf tendrils don't blow out whitespace
    r = np.hypot(coords[:, 0], coords[:, 1])
    p96 = max(float(np.percentile(r, 96)), 1e-6)
    scale_arr = np.where(r > p96, (p96 + 0.35 * (r - p96)) / np.maximum(r, 1e-9), 1.0)
    coords *= scale_arr[:, None]
    max_xy = max(float(np.abs(coords).max()), 1e-6)
    coords /= max_xy
    for n, xy in zip(main_nodes, coords):
        pos[n] = xy

    # Pack small disconnected components neatly in a tight horizontal shelf just below the main body
    satellites = comps[1:]
    if satellites:
        xs_m = coords[:, 0]
        ys_m = coords[:, 1]
        x_lo, x_hi = float(xs_m.min()) * 0.90, float(xs_m.max()) * 0.90
        y_base = float(ys_m.min()) - 0.14
        n_sat = len(satellites)
        for idx, comp in enumerate(satellites):
            sub_nodes = sorted(comp)
            frac = (idx + 0.5) / max(n_sat, 1)
            cx = x_lo + (x_hi - x_lo) * frac
            cy = y_base - (0.045 if idx % 2 == 1 else 0.0)
            if len(sub_nodes) == 1:
                pos[sub_nodes[0]] = np.array([cx, cy])
            else:
                H_sub = G.subgraph(sub_nodes)
                sub_pos = nx.spring_layout(H_sub, seed=seed + idx + 1, iterations=50)
                sc = np.array([sub_pos[n] for n in sub_nodes], dtype=float)
                sc -= sc.mean(axis=0)
                sr = max(float(np.abs(sc).max()), 1e-6)
                scale = min(0.055, 0.022 * math.sqrt(len(sub_nodes)))
                sc = sc / sr * scale
                for n, xy in zip(sub_nodes, sc):
                    pos[n] = np.array([cx + xy[0], cy + xy[1]])

    return pos


def _arc_midpoint(p0: np.ndarray, p1: np.ndarray, rad: float) -> np.ndarray:
    """Midpoint of matplotlib's arc3 quadratic Bezier curve with curvature `rad`."""
    mid = 0.5 * (p0 + p1)
    d = p1 - p0
    perp = np.array([-d[1], d[0]])
    # Quadratic Bezier midpoint at t=0.5 is 0.5*mid + 0.5*ctrl where ctrl = mid + rad*perp
    return mid + 0.5 * rad * perp


def _place_labels_no_overlap(
    anchors: list[tuple[str, float, float, str]],
    obstacles: list[tuple[float, float, float, float]],
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> list[tuple[str, float, float, float, float, str, float, float]]:
    """Strict non-overlapping placement for hub labels, avoiding both each other and fixed obstacles."""
    if not anchors:
        return []

    x_span = xlim[1] - xlim[0]
    y_span = ylim[1] - ylim[0]

    items = []
    for text, ax, ay, color in anchors:
        ang = math.atan2(ay, ax) if (abs(ax) > 1e-4 or abs(ay) > 1e-4) else 0.7
        lx = ax + 0.11 * x_span * math.cos(ang)
        ly = ay + 0.11 * y_span * math.sin(ang)
        # Generous footprint for 11pt bold pills
        hw = (0.0112 * len(text) + 0.032) * x_span
        hh = 0.042 * y_span
        items.append([text, ax, ay, lx, ly, hw, hh, color])

    pad_x = 0.018 * x_span
    pad_y = 0.020 * y_span

    for _ in range(320):
        moved = False
        # Label-vs-label repulsion
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                dx = items[i][3] - items[j][3]
                dy = items[i][4] - items[j][4]
                min_dx = items[i][5] + items[j][5] + pad_x
                min_dy = items[i][6] + items[j][6] + pad_y
                if abs(dx) < min_dx and abs(dy) < min_dy:
                    moved = True
                    ox = (min_dx - abs(dx)) * 0.56
                    oy = (min_dy - abs(dy)) * 0.56
                    sx = 1.0 if dx >= 0 else -1.0
                    sy = 1.0 if dy >= 0 else -1.0
                    if ox < oy:
                        items[i][3] += sx * ox
                        items[j][3] -= sx * ox
                    else:
                        items[i][4] += sy * oy
                        items[j][4] -= sy * oy

        # Label-vs-fixed-obstacle (predicate pills) repulsion
        for it in items:
            for ox_c, oy_c, o_hw, o_hh in obstacles:
                dx = it[3] - ox_c
                dy = it[4] - oy_c
                min_dx = it[5] + o_hw + pad_x
                min_dy = it[6] + o_hh + pad_y
                if abs(dx) < min_dx and abs(dy) < min_dy:
                    moved = True
                    ox = (min_dx - abs(dx)) * 1.05
                    oy = (min_dy - abs(dy)) * 1.05
                    sx = 1.0 if dx >= 0 else -1.0
                    sy = 1.0 if dy >= 0 else -1.0
                    if ox < oy:
                        it[3] += sx * ox
                    else:
                        it[4] += sy * oy

        # Gentle pull toward anchor + clamp inside frame
        for it in items:
            it[3] += (it[1] - it[3]) * 0.010
            it[4] += (it[2] - it[4]) * 0.010
            it[3] = min(max(it[3], xlim[0] + it[5] + 0.01 * x_span), xlim[1] - it[5] - 0.01 * x_span)
            it[4] = min(max(it[4], ylim[0] + it[6] + 0.01 * y_span), ylim[1] - it[6] - 0.01 * y_span)
        if not moved:
            break

    return [(it[0], it[1], it[2], it[3], it[4], it[7], it[5], it[6]) for it in items]


def render_hairball(
    gstats: dict,
    output: Path,
    *,
    max_labels: int = 8,
    seed: int = 42,
    dpi: int = 200,
) -> dict:
    """Render tight, calm biological entity network with a separate clean example-triple strip below (no title/subtitle)."""
    G = build_bio_network(gstats)
    pos = compute_layout(G, seed=seed)
    examples = select_example_triples(gstats, G, max_examples=2)

    has_examples = len(examples) > 0
    if has_examples:
        fig, (ax, ax_ex) = plt.subplots(
            2, 1,
            figsize=(10.5, 8.0),
            facecolor="white",
            gridspec_kw={"height_ratios": [6.4, 1.05], "hspace": 0.14},
        )
    else:
        fig, ax = plt.subplots(figsize=(10.5, 7.0), facecolor="white")
        ax_ex = None

    ax.set_facecolor("white")
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    if len(G) > 0:
        # Calm, subtle edges throughout the hairball (zero clutter inside the network)
        for u, v, d in G.edges(data=True):
            x0, y0 = pos[u]
            x1, y1 = pos[v]
            lw = 0.50 + 0.35 * math.log1p(d["claims"])
            if d["neg_only"]:
                ax.plot([x0, x1], [y0, y1], color="#C46D6D", alpha=0.35, lw=lw, ls="--", zorder=1)
            else:
                ax.plot([x0, x1], [y0, y1], color="#CBD5E1", alpha=0.48, lw=lw, zorder=1)

        nodes_sorted = sorted(
            G.nodes(),
            key=lambda n: (G.degree(n), G.nodes[n]["claim_support"]),
        )
        xs = [pos[n][0] for n in nodes_sorted]
        ys = [pos[n][1] for n in nodes_sorted]
        colors = [LABEL_COLORS.get(G.nodes[n]["label"], DEFAULT_COLOR) for n in nodes_sorted]
        sizes = [
            24.0 + 34.0 * math.sqrt(G.degree(n)) + 4.5 * math.sqrt(G.nodes[n]["claim_support"])
            for n in nodes_sorted
        ]
        ax.scatter(xs, ys, s=sizes, c=colors, edgecolors="white", linewidths=0.75, alpha=0.88, zorder=3)

        x_lo, x_hi = min(xs), max(xs)
        y_lo, y_hi = min(ys), max(ys)
        xr = max(x_hi - x_lo, 0.5)
        yr = max(y_hi - y_lo, 0.5)
        init_xlim = (x_lo - 0.14 * xr, x_hi + 0.14 * xr)
        init_ylim = (y_lo - 0.12 * yr, y_hi + 0.14 * yr)

        # Select top ~8 named hubs (deduplicated)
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
        placed = _place_labels_no_overlap(anchors, [], init_xlim, init_ylim)

        # Tighten final xlim/ylim to 5% around all nodes + placed label boxes
        all_xmin = min([x_lo] + [lx - hw for _, _, _, lx, _, _, hw, _ in placed])
        all_xmax = max([x_hi] + [lx + hw for _, _, _, lx, _, _, hw, _ in placed])
        all_ymin = min([y_lo] + [ly - hh for _, _, _, _, ly, _, _, hh in placed])
        all_ymax = max([y_hi] + [ly + hh for _, _, _, _, ly, _, _, hh in placed])
        fx = max(all_xmax - all_xmin, 0.5)
        fy = max(all_ymax - all_ymin, 0.5)
        ax.set_xlim(all_xmin - 0.05 * fx, all_xmax + 0.05 * fx)
        ax.set_ylim(all_ymin - 0.05 * fy, all_ymax + 0.05 * fy)

        for text, ax_x, ax_y, lx, ly, col, _hw, _hh in placed:
            ax.annotate(
                text,
                xy=(ax_x, ax_y),
                xytext=(lx, ly),
                fontsize=11.0,
                fontweight="bold",
                color="#1E293B",
                ha="center",
                va="center",
                bbox=dict(boxstyle="round,pad=0.28", facecolor="white", edgecolor=col, alpha=0.94, lw=1.15),
                arrowprops=dict(arrowstyle="-", color="#94A3B8", lw=0.85, shrinkA=3, shrinkB=4),
                zorder=5,
            )

        # Compact single-row legend right below the hairball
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
            loc="upper center",
            bbox_to_anchor=(0.5, -0.01),
            frameon=False,
            fontsize=10.0,
            ncol=min(len(legend_items), 6),
            columnspacing=1.1,
            handletextpad=0.35,
        )

    # Separate, ultra-clean example triple callout strip below the hairball
    if ax_ex is not None and examples:
        ax_ex.set_facecolor("#F8FAFC")
        for spine in ax_ex.spines.values():
            spine.set_edgecolor("#E2E8F0")
            spine.set_linewidth(1.0)
        ax_ex.set_xticks([])
        ax_ex.set_yticks([])
        ax_ex.set_xlim(0.0, 1.0)
        ax_ex.set_ylim(0.0, 1.0)

        n_ex = len(examples)
        ys_row = [0.50] if n_ex == 1 else [0.70, 0.28]
        for ex, y_row in zip(examples, ys_row):
            s_id, o_id = ex["subject"], ex["object"]
            s_lbl = G.nodes[s_id]["label"]
            o_lbl = G.nodes[o_id]["label"]
            s_name = G.nodes[s_id]["display_name"]
            o_name = G.nodes[o_id]["display_name"]
            s_col = LABEL_COLORS.get(s_lbl, DEFAULT_COLOR)
            o_col = LABEL_COLORS.get(o_lbl, DEFAULT_COLOR)
            n_claims = len(ex.get("claim_ids") or [])
            claim_tag = f"  ({n_claims} claims)" if n_claims > 1 else ("  (1 claim)" if n_claims == 1 else "")

            # Subject pill (left)
            ax_ex.text(
                0.245, y_row, f"{s_lbl}: {s_name}",
                fontsize=9.6, fontweight="bold", color="#1E293B",
                ha="right", va="center",
                bbox=dict(boxstyle="round,pad=0.28", facecolor="white", edgecolor=s_col, lw=1.3),
                zorder=4,
            )
            # Clean directional arrow across center
            arrow = FancyArrowPatch(
                (0.265, y_row), (0.505, y_row),
                arrowstyle="-|>,head_length=7.0,head_width=4.2",
                color="#475569", linewidth=1.6, zorder=2,
            )
            ax_ex.add_patch(arrow)
            # Predicate pill centered on arrow
            ax_ex.text(
                0.382, y_row, ex["predicate"],
                fontsize=8.6, fontweight="bold", color="white",
                ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.24", facecolor="#334155", edgecolor="white", lw=0.8),
                zorder=5,
            )
            # Object pill (right)
            ax_ex.text(
                0.525, y_row, f"{o_lbl}: {o_name}",
                fontsize=9.6, fontweight="bold", color="#1E293B",
                ha="left", va="center",
                bbox=dict(boxstyle="round,pad=0.28", facecolor="white", edgecolor=o_col, lw=1.3),
                zorder=4,
            )
            if claim_tag:
                ax_ex.text(
                    0.978, y_row, claim_tag.strip(),
                    fontsize=8.8, color="#64748B",
                    ha="right", va="center",
                )

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=dpi, facecolor="white", bbox_inches="tight", pad_inches=0.12)
    plt.close(fig)
    return {
        "output": output,
        "network_nodes": len(G),
        "network_edges": G.number_of_edges(),
        "examples": [
            f"{G.nodes[e['subject']]['display_name']} --[{e['predicate']}]--> {G.nodes[e['object']]['display_name']}"
            for e in examples
        ],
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

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=dpi, facecolor="white", bbox_inches="tight", pad_inches=0.14)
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
    ap.add_argument("--max-labels", type=int, default=8, help="Maximum hub labels to place on the hairball network")
    ap.add_argument("--seed", type=int, default=42, help="Random seed for deterministic layout")
    ap.add_argument("--dpi", type=int, default=200, help="Output DPI")
    a = ap.parse_args(argv)

    us = _load_update_stats()
    gstats = us.compute_graph_stats(a.root)
    hb = render_hairball(gstats, a.hairball_output, max_labels=a.max_labels, seed=a.seed, dpi=a.dpi)
    cp = render_composition(gstats, a.composition_output, dpi=a.dpi)
    print(
        f"Hairball saved -> {hb['output']} ({hb['network_nodes']} entities, {hb['network_edges']} pairs; "
        f"examples: {', '.join(hb['examples'])})\n"
        f"Composition saved -> {cp['output']} ({cp['total_nodes']} nodes, {cp['typed_biological_edges']} typed edges)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
