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
from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch
from mpl_toolkits.mplot3d import proj3d
from mpl_toolkits.mplot3d.art3d import Line3DCollection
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
    "Assertion": "#C99A4E",     # warm antique gold
}
DEFAULT_COLOR = "#8C98A9"
EDGE_BAR_COLOR = "#64829E"

# Group Biolink predicates into 3 intuitive edge line styles for the biological network
THERAPEUTIC_PREDICATES = frozenset({"TREATS", "BENEFICIAL_IN_MODELS_OF", "HAS_ADVERSE_EVENT"})
MOLECULAR_PREDICATES = frozenset({"INHIBITS", "ACTIVATES", "ENCODES", "PART_OF", "HOMOLOGOUS_TO", "FOUND_IN", "TARGETS"})

EDGE_STYLE_SPEC: dict[str, dict[str, str]] = {
    "clinical": {"ls": "-", "color": "#8E9BAE", "label": "Disease / Phenotype"},
    "molecular": {"ls": "--", "color": "#7D7396", "label": "Molecular / Pathway"},
    "therapeutic": {"ls": ":", "color": "#558574", "label": "Therapeutic / Safety"},
}

# Preferred iconic NF1 triples to highlight if present in the compiled graph
PREFERRED_EXAMPLE_TRIPLES: list[tuple[str, str, str]] = [
    ("CHEBI:90227", "TREATS", "MONDO:0003304"),             # Selumetinib --[TREATS]--> Plexiform neurofibroma
    ("UniProtKB:Q04690", "INHIBITS", "GO:0070371"),         # Neurofibromin --[INHIBITS]--> ERK1 and ERK2 cascade
    ("MONDO:0018975", "HAS_PHENOTYPE", "HP:0000957"),       # Neurofibromatosis type 1 --[HAS_PHENOTYPE]--> Cafe-au-lait spot
    ("MONDO:0018975", "HAS_PHENOTYPE", "HP:0009737"),       # Neurofibromatosis type 1 --[HAS_PHENOTYPE]--> Lisch nodules
    ("CHEBI:88249", "INHIBITS", "GO:0070371"),              # Mirdametinib --[INHIBITS]--> ERK1 and ERK2 cascade
    ("NCBIGene:4763", "ENCODES", "UniProtKB:P21359"),       # NF1 --[ENCODES]--> Neurofibromin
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
                    is_named=not _is_curie_fallback(nid, names),
                    claim_support=node_claims[nid],
                )
        preds = acc["preds"]
        if preds & THERAPEUTIC_PREDICATES:
            edge_group = "therapeutic"
        elif preds & MOLECULAR_PREDICATES:
            edge_group = "molecular"
        else:
            edge_group = "clinical"
        G.add_edge(
            u,
            v,
            weight=1.0 + 0.35 * math.log1p(acc["claims"]),
            claims=acc["claims"],
            neg_only=acc["has_neg"] and not acc["has_pos"],
            edge_group=edge_group,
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
    """Community-seeded, degree- and edge-weighted spring layout for crisp biological clusters."""
    if len(G) == 0:
        return {}

    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    pos: dict[str, np.ndarray] = {}

    main_nodes = sorted(comps[0])
    H_main = G.subgraph(main_nodes)

    if len(H_main) >= 12:
        # 1. Deterministic Louvain community detection on the main connected component
        raw_comms = nx.community.louvain_communities(H_main, weight="weight", resolution=1.1, seed=seed)
        comms = sorted([sorted(c) for c in raw_comms], key=lambda c: (-len(c), c[0]))
        node_to_comm = {n: idx for idx, members in enumerate(comms) for n in members}

        # 2. Lay out community centroids via a weighted community super-graph
        super_G = nx.Graph()
        for idx, members in enumerate(comms):
            super_G.add_node(idx, size=len(members))
        for u, v in H_main.edges():
            cu, cv = node_to_comm[u], node_to_comm[v]
            if cu != cv:
                if super_G.has_edge(cu, cv):
                    super_G[cu][cv]["w"] += 1.0
                else:
                    super_G.add_edge(cu, cv, w=1.0)

        super_pos = nx.spring_layout(
            super_G, weight="w", k=1.45 / math.sqrt(max(len(comms), 1)), iterations=160, seed=seed
        )
        c_coords = np.array([super_pos[i] for i in range(len(comms))], dtype=float)
        c_coords -= c_coords.mean(axis=0)
        c_max = max(float(np.abs(c_coords).max()), 1e-6)
        c_coords = c_coords / c_max * 1.15

        # Enforce minimum centroid separation proportional to cluster sizes so clusters never collapse
        radii = [0.14 + 0.032 * math.sqrt(len(m)) for m in comms]
        for _ in range(80):
            for i in range(len(comms)):
                for j in range(i + 1, len(comms)):
                    diff = c_coords[i] - c_coords[j]
                    dist = float(np.hypot(diff[0], diff[1]))
                    min_d = radii[i] + radii[j] + 0.12
                    if dist < min_d:
                        direction = diff / max(dist, 1e-6) if dist > 1e-6 else np.array([1.0, 0.0])
                        push = 0.52 * (min_d - dist) * direction
                        c_coords[i] += push
                        c_coords[j] -= push

        # 3. Initialize nodes cleanly around their community centroid (hubs centered, leaves fanned out)
        rng = np.random.default_rng(seed)
        init_pos: dict[str, np.ndarray] = {}
        for ci, members in enumerate(comms):
            cx, cy = c_coords[ci]
            members_by_deg = sorted(members, key=lambda n: (-H_main.degree(n), n))
            for rank, n in enumerate(members_by_deg):
                if rank == 0:
                    init_pos[n] = np.array([cx, cy], dtype=float)
                else:
                    angle = 2.0 * math.pi * (rank / max(len(members_by_deg) - 1, 1)) + float(rng.uniform(-0.15, 0.15))
                    r_init = (0.06 + 0.14 * math.sqrt(rank / max(len(members_by_deg), 1)))
                    init_pos[n] = np.array([cx + r_init * math.cos(angle), cy + r_init * math.sin(angle)], dtype=float)

        # 4. Build degree- & cluster-weighted graph for spring_layout:
        #    strong intra-community attraction + weak inter-community / mega-hub-bridging attraction
        H_layout = nx.Graph()
        H_layout.add_nodes_from(H_main.nodes())
        for u, v, d in H_main.edges(data=True):
            same_comm = node_to_comm[u] == node_to_comm[v]
            du, dv = H_main.degree(u), H_main.degree(v)
            max_d = max(du, dv)
            claim_factor = 1.0 + 0.30 * math.log1p(d.get("claims", 1))
            if same_comm:
                # Cohesive biological clusters with degree damping so high-degree star leaves blossom cleanly
                lw = 1.65 * claim_factor / (1.0 + 0.16 * math.sqrt(max_d))
            else:
                # Weak cross-cluster pull (extra damping on mega-hubs) so distinct clusters stay separated
                lw = 0.09 * claim_factor / (1.0 + 0.25 * math.sqrt(max_d))
            H_layout.add_edge(u, v, layout_w=lw)

        k_val = 1.48 / math.sqrt(max(len(H_layout), 1))
        main_pos = nx.spring_layout(
            H_layout, pos=init_pos, weight="layout_w", k=k_val, iterations=300, seed=seed
        )
    else:
        k_val = 1.60 / math.sqrt(max(len(H_main), 1))
        main_pos = nx.spring_layout(H_main, seed=seed, k=k_val, iterations=180, weight="weight")

    coords = np.array([main_pos[n] for n in main_nodes], dtype=float)
    coords -= coords.mean(axis=0)
    # Softly compress extreme 97th-percentile tails so single leaf tendrils don't blow out whitespace
    r = np.hypot(coords[:, 0], coords[:, 1])
    p97 = max(float(np.percentile(r, 97)), 1e-6)
    scale_arr = np.where(r > p97, (p97 + 0.35 * (r - p97)) / np.maximum(r, 1e-9), 1.0)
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
        y_base = float(ys_m.min()) - 0.13
        n_sat = len(satellites)
        for idx, comp in enumerate(satellites):
            sub_nodes = sorted(comp)
            frac = (idx + 0.5) / max(n_sat, 1)
            cx = x_lo + (x_hi - x_lo) * frac
            cy = y_base - (0.042 if idx % 2 == 1 else 0.0)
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


def _place_labels_in_margins(
    anchors: list[tuple[str, float, float, str]],
    x_lo: float,
    x_hi: float,
    y_lo: float,
    y_hi: float,
) -> list[tuple[str, float, float, float, float, str, str]]:
    """Place hub labels cleanly in the left/right outer whitespace margins with non-crossing leader lines."""
    if not anchors:
        return []

    x_mid = 0.5 * (x_lo + x_hi)
    xr = max(x_hi - x_lo, 0.5)
    yr = max(y_hi - y_lo, 0.5)

    left = sorted([a for a in anchors if a[1] < x_mid], key=lambda a: a[2], reverse=True)
    right = sorted([a for a in anchors if a[1] >= x_mid], key=lambda a: a[2], reverse=True)

    # Rebalance if one side is heavily skewed (e.g. 7 on one side, 1 on the other)
    while len(left) > len(right) + 2:
        # Move the rightmost element of left to right
        move = max(left, key=lambda a: a[1])
        left.remove(move)
        right.append(move)
    while len(right) > len(left) + 2:
        move = min(right, key=lambda a: a[1])
        right.remove(move)
        left.append(move)

    left.sort(key=lambda a: a[2], reverse=True)
    right.sort(key=lambda a: a[2], reverse=True)

    def _distribute_y(group: list[tuple[str, float, float, str]]) -> list[float]:
        n = len(group)
        if n == 0:
            return []
        if n == 1:
            return [group[0][2]]
        # Evenly spaced vertical slots spanning the node cloud's y-range, pulled gently toward true y
        lo = y_lo + 0.08 * yr
        hi = y_hi - 0.04 * yr
        min_gap = max(0.14 * yr, (hi - lo) / max(n, 1) * 0.72)
        ys = [g[2] for g in group]
        # Iterative top-to-bottom spacing enforcement
        for _ in range(40):
            for i in range(1, n):
                if ys[i - 1] - ys[i] < min_gap:
                    mid = 0.5 * (ys[i - 1] + ys[i])
                    ys[i - 1] = mid + 0.5 * min_gap
                    ys[i] = mid - 0.5 * min_gap
            # Keep within vertical bounds
            if ys[0] > hi:
                shift = ys[0] - hi
                ys = [y - shift for y in ys]
            if ys[-1] < lo:
                shift = lo - ys[-1]
                ys = [y + shift for y in ys]
        return ys

    placed: list[tuple[str, float, float, float, float, str, str]] = []
    x_left = x_lo - 0.055 * xr
    x_right = x_hi + 0.055 * xr

    for (text, ax, ay, col), ly in zip(left, _distribute_y(left)):
        placed.append((text, ax, ay, x_left, ly, col, "right"))
    for (text, ax, ay, col), ly in zip(right, _distribute_y(right)):
        placed.append((text, ax, ay, x_right, ly, col, "left"))

    return placed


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
    examples = select_example_triples(gstats, G, max_examples=3)

    has_examples = len(examples) > 0
    if has_examples:
        ex_height = 1.15 if len(examples) <= 2 else 1.65
        fig, (ax, ax_ex) = plt.subplots(
            2, 1,
            figsize=(10.5, 7.1 + ex_height),
            facecolor="white",
            gridspec_kw={"height_ratios": [6.4, ex_height], "hspace": 0.22},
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
        # Distinct edge line styles by biological relationship category (solid, dashed, dotted)
        present_edge_groups: set[str] = set()
        for u, v, d in G.edges(data=True):
            x0, y0 = pos[u]
            x1, y1 = pos[v]
            grp = d.get("edge_group", "clinical")
            present_edge_groups.add(grp)
            spec = EDGE_STYLE_SPEC[grp]
            lw = (1.30 if grp == "therapeutic" else 1.10) + 0.48 * math.log1p(d["claims"])
            col = "#B85D5D" if d["neg_only"] else spec["color"]
            alpha = 0.72 if grp in ("therapeutic", "molecular") else 0.58
            ax.plot([x0, x1], [y0, y1], color=col, alpha=alpha, lw=lw, ls=spec["ls"], zorder=1)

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
        # Semi-transparent nodes so dense clusters show density and underlying edges peek through
        ax.scatter(xs, ys, s=sizes, c=colors, edgecolors="white", linewidths=0.70, alpha=0.72, zorder=3)

        x_lo, x_hi = min(xs), max(xs)
        y_lo, y_hi = min(ys), max(ys)
        xr = max(x_hi - x_lo, 0.5)
        yr = max(y_hi - y_lo, 0.5)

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
        placed = _place_labels_in_margins(anchors, x_lo, x_hi, y_lo, y_hi)

        # Leave room on left/right margins for the labels so zero labels overlap any node
        ax.set_xlim(x_lo - 0.42 * xr, x_hi + 0.42 * xr)
        ax.set_ylim(y_lo - 0.06 * yr, y_hi + 0.06 * yr)

        for text, ax_x, ax_y, lx, ly, col, ha in placed:
            ax.annotate(
                text,
                xy=(ax_x, ax_y),
                xytext=(lx, ly),
                fontsize=10.5,
                fontweight="bold",
                color="#1E293B",
                ha=ha,
                va="center",
                bbox=dict(boxstyle="round,pad=0.28", facecolor="white", edgecolor=col, alpha=0.96, lw=1.2),
                arrowprops=dict(arrowstyle="-", color="#64748B", lw=1.0, shrinkA=3, shrinkB=5),
                zorder=5,
            )

        # Compact node-type legend + edge-style legend right below the hairball
        net_label_counts: dict[str, int] = defaultdict(int)
        for n in G.nodes():
            net_label_counts[G.nodes[n]["label"]] += 1
        node_legend_items = [
            Line2D(
                [0], [0], marker="o", color="w",
                markerfacecolor=LABEL_COLORS.get(lbl, DEFAULT_COLOR),
                markeredgecolor="white", markersize=8.5, alpha=0.78,
                label=f"{lbl} ({cnt})",
            )
            for lbl, cnt in sorted(net_label_counts.items(), key=lambda kv: -kv[1])
        ]
        node_leg = ax.legend(
            handles=node_legend_items,
            loc="upper center",
            bbox_to_anchor=(0.5, -0.005),
            frameon=False,
            fontsize=9.8,
            ncol=min(len(node_legend_items), 6),
            columnspacing=1.1,
            handletextpad=0.35,
        )
        ax.add_artist(node_leg)

        edge_legend_items = [
            Line2D(
                [0], [0], color=EDGE_STYLE_SPEC[grp]["color"],
                lw=1.8, ls=EDGE_STYLE_SPEC[grp]["ls"],
                label=EDGE_STYLE_SPEC[grp]["label"],
            )
            for grp in ("clinical", "molecular", "therapeutic")
            if grp in present_edge_groups
        ]
        if edge_legend_items:
            ax.legend(
                handles=edge_legend_items,
                loc="upper center",
                bbox_to_anchor=(0.5, -0.068),
                frameon=False,
                fontsize=9.2,
                ncol=len(edge_legend_items),
                columnspacing=1.6,
                handlelength=2.4,
                handletextpad=0.5,
            )

    # Separate, clearly labeled example triples callout box below the hairball
    if ax_ex is not None and examples:
        ax_ex.set_facecolor("#F8FAFC")
        for spine in ax_ex.spines.values():
            spine.set_edgecolor("#CBD5E1")
            spine.set_linewidth(1.0)
        ax_ex.set_xticks([])
        ax_ex.set_yticks([])
        ax_ex.set_xlim(0.0, 1.0)
        ax_ex.set_ylim(0.0, 1.0)

        ax_ex.text(
            0.018, 0.90, "Example triples",
            fontsize=9.6, fontweight="bold", color="#334155",
            ha="left", va="center",
        )

        n_ex = len(examples)
        if n_ex == 1:
            ys_row = [0.42]
        elif n_ex == 2:
            ys_row = [0.60, 0.24]
        else:
            ys_row = [0.67, 0.41, 0.15]

        for ex, y_row in zip(examples, ys_row):
            s_id, o_id = ex["subject"], ex["object"]
            s_lbl = G.nodes[s_id]["label"]
            o_lbl = G.nodes[o_id]["label"]
            s_name = G.nodes[s_id]["display_name"]
            o_name = G.nodes[o_id]["display_name"]
            s_col = LABEL_COLORS.get(s_lbl, DEFAULT_COLOR)
            o_col = LABEL_COLORS.get(o_lbl, DEFAULT_COLOR)
            n_claims = len(ex.get("claim_ids") or [])
            claim_tag = f"({n_claims} claims)" if n_claims > 1 else ("(1 claim)" if n_claims == 1 else "")

            # Subject pill (left)
            ax_ex.text(
                0.338, y_row, f"{s_lbl}: {s_name}",
                fontsize=9.0, fontweight="bold", color="#1E293B",
                ha="right", va="center",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor=s_col, lw=1.25),
                zorder=4,
            )
            # Clean directional arrow across center
            arrow = FancyArrowPatch(
                (0.352, y_row), (0.550, y_row),
                arrowstyle="-|>,head_length=6.8,head_width=4.0",
                color="#475569", linewidth=1.55, zorder=2,
            )
            ax_ex.add_patch(arrow)
            # Predicate pill centered on arrow
            ax_ex.text(
                0.448, y_row, ex["predicate"],
                fontsize=8.0, fontweight="bold", color="white",
                ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.21", facecolor="#334155", edgecolor="white", lw=0.8),
                zorder=5,
            )
            # Object pill (right)
            ax_ex.text(
                0.562, y_row, f"{o_lbl}: {o_name}",
                fontsize=9.0, fontweight="bold", color="#1E293B",
                ha="left", va="center",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor=o_col, lw=1.25),
                zorder=4,
            )
            if claim_tag:
                ax_ex.text(
                    0.982, y_row, claim_tag,
                    fontsize=8.6, color="#64748B",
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


def compute_layout_3d(G: nx.Graph, seed: int = 42) -> dict[str, np.ndarray]:
    """Community-seeded, degree- and edge-weighted 3D spring layout on the main connected component."""
    if len(G) == 0:
        return {}

    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    main_nodes = sorted(comps[0])
    H_main = G.subgraph(main_nodes)

    if len(H_main) >= 12:
        raw_comms = nx.community.louvain_communities(H_main, weight="weight", resolution=1.1, seed=seed)
        comms = sorted([sorted(c) for c in raw_comms], key=lambda c: (-len(c), c[0]))
        node_to_comm = {n: idx for idx, members in enumerate(comms) for n in members}

        super_G = nx.Graph()
        for idx, members in enumerate(comms):
            super_G.add_node(idx, size=len(members))
        for u, v in H_main.edges():
            cu, cv = node_to_comm[u], node_to_comm[v]
            if cu != cv:
                if super_G.has_edge(cu, cv):
                    super_G[cu][cv]["w"] += 1.0
                else:
                    super_G.add_edge(cu, cv, w=1.0)

        super_pos = nx.spring_layout(
            super_G, dim=3, weight="w", k=1.5 / math.sqrt(max(len(comms), 1)), iterations=160, seed=seed
        )
        c_coords = np.array([super_pos[i] for i in range(len(comms))], dtype=float)
        c_coords -= c_coords.mean(axis=0)
        c_coords = c_coords / max(float(np.abs(c_coords).max()), 1e-6) * 1.15

        radii = [0.16 + 0.035 * math.sqrt(len(m)) for m in comms]
        for _ in range(80):
            for i in range(len(comms)):
                for j in range(i + 1, len(comms)):
                    diff = c_coords[i] - c_coords[j]
                    dist = float(np.linalg.norm(diff))
                    min_d = radii[i] + radii[j] + 0.14
                    if dist < min_d:
                        direction = diff / max(dist, 1e-6) if dist > 1e-6 else np.array([1.0, 0.0, 0.0])
                        push = 0.52 * (min_d - dist) * direction
                        c_coords[i] += push
                        c_coords[j] -= push

        rng = np.random.default_rng(seed)
        init_pos: dict[str, np.ndarray] = {}
        for ci, members in enumerate(comms):
            center = c_coords[ci]
            for rank, n in enumerate(sorted(members, key=lambda x: (-H_main.degree(x), x))):
                if rank == 0:
                    init_pos[n] = center.copy()
                else:
                    vec = rng.normal(size=3)
                    vec /= max(float(np.linalg.norm(vec)), 1e-6)
                    r_init = 0.08 + 0.16 * math.sqrt(rank / max(len(members), 1))
                    init_pos[n] = center + r_init * vec

        H_layout = nx.Graph()
        H_layout.add_nodes_from(H_main.nodes())
        for u, v, d in H_main.edges(data=True):
            same_comm = node_to_comm[u] == node_to_comm[v]
            max_d = max(H_main.degree(u), H_main.degree(v))
            claim_factor = 1.0 + 0.30 * math.log1p(d.get("claims", 1))
            if same_comm:
                lw = 1.75 * claim_factor / (1.0 + 0.15 * math.sqrt(max_d))
            else:
                lw = 0.10 * claim_factor / (1.0 + 0.25 * math.sqrt(max_d))
            H_layout.add_edge(u, v, layout_w=lw)

        k_val = 1.55 / math.sqrt(max(len(H_layout), 1))
        main_pos = nx.spring_layout(
            H_layout, dim=3, pos=init_pos, weight="layout_w", k=k_val, iterations=260, seed=seed
        )
    else:
        main_pos = nx.spring_layout(H_main, dim=3, seed=seed, iterations=120, weight="weight")

    coords = np.array([main_pos[n] for n in main_nodes], dtype=float)
    coords -= coords.mean(axis=0)
    r = np.linalg.norm(coords, axis=1)
    p97 = max(float(np.percentile(r, 97)), 1e-6)
    scale_arr = np.where(r > p97, (p97 + 0.35 * (r - p97)) / np.maximum(r, 1e-9), 1.0)
    coords *= scale_arr[:, None]
    coords /= max(float(np.abs(coords).max()), 1e-6)
    return {n: xyz for n, xyz in zip(main_nodes, coords)}


def select_rotating_label_sets(H: nx.Graph, per_set: int = 8) -> tuple[list[str], list[str]]:
    """Select Set 1 (top named hubs) and Set 2 (diverse named entities across ontology labels)."""
    ranked = sorted(
        H.nodes(),
        key=lambda n: (H.nodes[n]["is_named"], H.degree(n) * 2.0 + math.sqrt(H.nodes[n]["claim_support"])),
        reverse=True,
    )
    set1: list[str] = []
    seen_disp: set[str] = set()
    for n in ranked:
        disp = H.nodes[n]["display_name"].lower()
        if disp in seen_disp:
            continue
        seen_disp.add(disp)
        set1.append(n)
        if len(set1) >= per_set:
            break

    # Set 2: round-robin across distinct entity labels (Drug, Gene, Pathway, Disease, Phenotype, Protein)
    set1_ids = set(set1)
    by_label: dict[str, list[str]] = defaultdict(list)
    for n in ranked:
        if n in set1_ids or not H.nodes[n]["is_named"]:
            continue
        disp = H.nodes[n]["display_name"].lower()
        if disp in seen_disp:
            continue
        by_label[H.nodes[n]["label"]].append(n)

    label_order = ["Drug", "Gene", "Pathway", "Disease", "Phenotype", "Protein"]
    other_labels = [lbl for lbl in sorted(by_label) if lbl not in label_order]
    cycle_labels = [lbl for lbl in label_order + other_labels if by_label.get(lbl)]

    set2: list[str] = []
    while len(set2) < per_set and cycle_labels:
        next_cycle: list[str] = []
        for lbl in cycle_labels:
            while by_label[lbl]:
                cand = by_label[lbl].pop(0)
                disp = H.nodes[cand]["display_name"].lower()
                if disp not in seen_disp:
                    seen_disp.add(disp)
                    set2.append(cand)
                    break
            if by_label[lbl]:
                next_cycle.append(lbl)
            if len(set2) >= per_set:
                break
        cycle_labels = next_cycle

    # Backfill if a tiny test fixture has fewer than 2*per_set named entities
    if len(set2) < per_set:
        for n in ranked:
            if n not in set1_ids and n not in set2:
                set2.append(n)
                if len(set2) >= per_set:
                    break

    return set1, set2


def render_hairball_3d_gif(
    gstats: dict,
    output: Path,
    *,
    n_frames: int = 80,
    fps: int = 16,
    seed: int = 42,
    dpi: int = 115,
    preview_dir: Path | None = None,
) -> dict:
    """Render an 80-frame 360-degree 3D rotating GIF with fixed margin labels and tracking arrows."""
    G_full = build_bio_network(gstats)
    pos3d = compute_layout_3d(G_full, seed=seed)
    H = G_full.subgraph(list(pos3d.keys()))
    examples = select_example_triples(gstats, G_full, max_examples=3)
    set1, set2 = select_rotating_label_sets(H, per_set=8)

    has_examples = len(examples) > 0
    fig = plt.figure(figsize=(10.5, 8.2 if has_examples else 6.8), facecolor="white", dpi=dpi)

    # 3D axes centered cleanly between the fixed left/right label margins
    ax_bottom = 0.255 if has_examples else 0.13
    ax_height = 0.725 if has_examples else 0.84
    ax = fig.add_axes([0.21, ax_bottom, 0.58, ax_height], projection="3d", facecolor="white")
    ax.set_axis_off()
    ax.set_box_aspect((1.0, 1.0, 0.90))

    segs_by_grp: dict[str, list] = defaultdict(list)
    lws_by_grp: dict[str, list] = defaultdict(list)
    for u, v, d in H.edges(data=True):
        grp = d.get("edge_group", "clinical")
        segs_by_grp[grp].append([pos3d[u], pos3d[v]])
        lws_by_grp[grp].append((1.30 if grp == "therapeutic" else 1.10) + 0.45 * math.log1p(d["claims"]))

    for grp in ("clinical", "molecular", "therapeutic"):
        if not segs_by_grp[grp]:
            continue
        spec = EDGE_STYLE_SPEC[grp]
        alpha = 0.72 if grp in ("therapeutic", "molecular") else 0.54
        lc = Line3DCollection(
            segs_by_grp[grp],
            colors=spec["color"],
            linewidths=lws_by_grp[grp],
            linestyles=spec["ls"],
            alpha=alpha,
        )
        ax.add_collection3d(lc)

    if len(H) > 0:
        nodes_sorted = sorted(H.nodes(), key=lambda n: (H.degree(n), H.nodes[n]["claim_support"]))
        xs = np.array([pos3d[n][0] for n in nodes_sorted])
        ys = np.array([pos3d[n][1] for n in nodes_sorted])
        zs = np.array([pos3d[n][2] for n in nodes_sorted])
        cols = [LABEL_COLORS.get(H.nodes[n]["label"], DEFAULT_COLOR) for n in nodes_sorted]
        sizes = [
            26.0 + 34.0 * math.sqrt(H.degree(n)) + 4.5 * math.sqrt(H.nodes[n]["claim_support"])
            for n in nodes_sorted
        ]
        ax.scatter(xs, ys, zs, s=sizes, c=cols, edgecolors="white", linewidths=0.70, alpha=0.72, depthshade=True)

    lim = 0.72
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_zlim(-lim, lim)

    # Compact two-row legend (node types + edge styles)
    net_label_counts: dict[str, int] = defaultdict(int)
    for n in H.nodes():
        net_label_counts[H.nodes[n]["label"]] += 1
    node_items = [
        Line2D(
            [0], [0], marker="o", color="w",
            markerfacecolor=LABEL_COLORS.get(lbl, DEFAULT_COLOR),
            markeredgecolor="white", markersize=8.0, alpha=0.80,
            label=f"{lbl} ({cnt})",
        )
        for lbl, cnt in sorted(net_label_counts.items(), key=lambda kv: -kv[1])
    ]
    edge_items = [
        Line2D([0], [0], color=EDGE_STYLE_SPEC[g]["color"], lw=1.8, ls=EDGE_STYLE_SPEC[g]["ls"], label=EDGE_STYLE_SPEC[g]["label"])
        for g in ("clinical", "molecular", "therapeutic") if segs_by_grp[g]
    ]
    leg_y1 = 0.228 if has_examples else 0.080
    leg_y2 = 0.188 if has_examples else 0.030
    if node_items:
        fig.legend(
            handles=node_items, loc="lower center", bbox_to_anchor=(0.5, leg_y1),
            frameon=False, fontsize=9.2, ncol=min(len(node_items), 6), columnspacing=1.0, handletextpad=0.35,
        )
    if edge_items:
        fig.legend(
            handles=edge_items, loc="lower center", bbox_to_anchor=(0.5, leg_y2),
            frameon=False, fontsize=8.8, ncol=len(edge_items), columnspacing=1.5, handlelength=2.3, handletextpad=0.45,
        )

    # Stationary Example triples callout box at bottom
    if has_examples:
        ax_ex = fig.add_axes([0.03, 0.015, 0.94, 0.155], facecolor="#F8FAFC")
        for spine in ax_ex.spines.values():
            spine.set_edgecolor("#CBD5E1")
            spine.set_linewidth(1.0)
        ax_ex.set_xticks([])
        ax_ex.set_yticks([])
        ax_ex.set_xlim(0.0, 1.0)
        ax_ex.set_ylim(0.0, 1.0)
        ax_ex.text(0.018, 0.90, "Example triples", fontsize=9.4, fontweight="bold", color="#334155", ha="left", va="center")
        ys_row = [0.42] if len(examples) == 1 else ([0.60, 0.24] if len(examples) == 2 else [0.67, 0.41, 0.15])
        for ex, y_row in zip(examples, ys_row):
            s_id, o_id = ex["subject"], ex["object"]
            s_lbl, o_lbl = G_full.nodes[s_id]["label"], G_full.nodes[o_id]["label"]
            s_name, o_name = G_full.nodes[s_id]["display_name"], G_full.nodes[o_id]["display_name"]
            s_col = LABEL_COLORS.get(s_lbl, DEFAULT_COLOR)
            o_col = LABEL_COLORS.get(o_lbl, DEFAULT_COLOR)
            n_claims = len(ex.get("claim_ids") or [])
            claim_tag = f"({n_claims} claims)" if n_claims > 1 else ("(1 claim)" if n_claims == 1 else "")
            ax_ex.text(
                0.338, y_row, f"{s_lbl}: {s_name}", fontsize=8.8, fontweight="bold", color="#1E293B",
                ha="right", va="center",
                bbox=dict(boxstyle="round,pad=0.24", facecolor="white", edgecolor=s_col, lw=1.2),
            )
            ax_ex.add_patch(FancyArrowPatch(
                (0.352, y_row), (0.550, y_row),
                arrowstyle="-|>,head_length=6.4,head_width=3.8", color="#475569", linewidth=1.45,
            ))
            ax_ex.text(
                0.448, y_row, ex["predicate"], fontsize=7.8, fontweight="bold", color="white",
                ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.20", facecolor="#334155", edgecolor="white", lw=0.8),
            )
            ax_ex.text(
                0.562, y_row, f"{o_lbl}: {o_name}", fontsize=8.8, fontweight="bold", color="#1E293B",
                ha="left", va="center",
                bbox=dict(boxstyle="round,pad=0.24", facecolor="white", edgecolor=o_col, lw=1.2),
            )
            if claim_tag:
                ax_ex.text(0.982, y_row, claim_tag, fontsize=8.4, color="#64748B", ha="right", va="center")

    # Full-figure overlay axes for fixed outside-margin labels + dynamically tracking leader arrows
    ax_ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor="none", zorder=20)
    ax_ov.set_xlim(0.0, 1.0)
    ax_ov.set_ylim(0.0, 1.0)
    ax_ov.set_axis_off()

    def _project_to_fig(nid: str) -> tuple[float, float]:
        p = pos3d[nid]
        x2, y2, _ = proj3d.proj_transform(float(p[0]), float(p[1]), float(p[2]), ax.get_proj())
        dx, dy = ax.transData.transform((x2, y2))
        fx, fy = fig.transFigure.inverted().transform((dx, dy))
        return float(fx), float(fy)

    def _assign_slots(entity_ids: list[str], ref_frame: int) -> list[tuple[str, float, float, str, float]]:
        """Assign up to 8 entities to 4 left + 4 right fixed margin slots ordered by projected y at ref_frame."""
        az = (ref_frame * 360.0 / max(n_frames, 1)) % 360.0
        el = 18.0 + 5.5 * math.sin(2.0 * math.pi * ref_frame / max(n_frames, 1))
        ax.view_init(elev=el, azim=az)
        fig.canvas.draw()

        proj = [(nid, *_project_to_fig(nid)) for nid in entity_ids]
        proj.sort(key=lambda t: t[1])  # sort by x so leftmost 4 go left, rightmost 4 go right
        half = min(4, len(proj) // 2 + (len(proj) % 2))
        left_grp = sorted(proj[:half], key=lambda t: -t[2])
        right_grp = sorted(proj[half:], key=lambda t: -t[2])

        y_slots = [0.85, 0.67, 0.49, 0.31] if has_examples else [0.84, 0.64, 0.44, 0.24]
        out: list[tuple[str, float, float, str, float]] = []
        for (nid, _x, _y), sy in zip(left_grp, y_slots):
            out.append((nid, 0.205, sy, "right", 0.212))
        for (nid, _x, _y), sy in zip(right_grp, y_slots):
            out.append((nid, 0.795, sy, "left", 0.788))
        return out

    half_frame = max(1, n_frames // 2)
    slots_set1 = _assign_slots(set1, 0)
    slots_set2 = _assign_slots(set2, half_frame) if set2 else slots_set1

    # Pre-create reusable Text pills and FancyArrowPatches for up to 8 slots
    n_slots = max(len(slots_set1), len(slots_set2))
    label_artists: list = []
    arrow_artists: list[FancyArrowPatch] = []
    for _ in range(n_slots):
        txt = ax_ov.text(
            0.5, 0.5, "", fontsize=9.2, fontweight="bold", color="#1E293B",
            ha="center", va="center",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#64748B", alpha=0.95, lw=1.15),
            zorder=25,
        )
        arr = FancyArrowPatch(
            (0.21, 0.5), (0.5, 0.5),
            arrowstyle="-|>,head_length=4.5,head_width=2.6",
            color="#64748B", linewidth=0.95, alpha=0.82, shrinkA=0, shrinkB=5, zorder=22,
        )
        ax_ov.add_patch(arr)
        label_artists.append(txt)
        arrow_artists.append(arr)

    preview_frames = {0, n_frames // 4, half_frame, (3 * n_frames) // 4} if preview_dir else set()
    if preview_dir:
        preview_dir.mkdir(parents=True, exist_ok=True)

    def update(frame: int):
        azim = (frame * 360.0 / max(n_frames, 1)) % 360.0
        elev = 18.0 + 5.5 * math.sin(2.0 * math.pi * frame / max(n_frames, 1))
        ax.view_init(elev=elev, azim=azim)
        fig.canvas.draw()

        active_slots = slots_set1 if frame < half_frame else slots_set2
        for i in range(n_slots):
            if i < len(active_slots):
                nid, lx, ly, ha, arr_x = active_slots[i]
                tx, ty = _project_to_fig(nid)
                col = LABEL_COLORS.get(H.nodes[nid]["label"], DEFAULT_COLOR)
                label_artists[i].set_visible(True)
                label_artists[i].set_position((lx, ly))
                label_artists[i].set_ha(ha)
                label_artists[i].set_text(H.nodes[nid]["display_name"])
                label_artists[i].get_bbox_patch().set_edgecolor(col)
                arrow_artists[i].set_visible(True)
                arrow_artists[i].set_positions((arr_x, ly), (tx, ty))
            else:
                label_artists[i].set_visible(False)
                arrow_artists[i].set_visible(False)

        if frame in preview_frames and preview_dir is not None:
            fig.savefig(preview_dir / f"frame_{frame:02d}.png", dpi=dpi, facecolor="white")
        return label_artists + arrow_artists

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    anim = FuncAnimation(fig, update, frames=n_frames, interval=int(1000 / max(fps, 1)), blit=False)
    anim.save(output, writer=PillowWriter(fps=fps))
    plt.close(fig)

    return {
        "output": output,
        "network_nodes": len(H),
        "network_edges": H.number_of_edges(),
        "frames": n_frames,
        "size_bytes": output.stat().st_size,
        "set1": [H.nodes[n]["display_name"] for n in set1],
        "set2": [H.nodes[n]["display_name"] for n in set2],
    }


def render_composition(
    gstats: dict,
    output: Path,
    *,
    dpi: int = 200,
) -> dict:
    """Render standalone Nodes-by-Label and Typed-Edges-by-Predicate horizontal bar charts (no title/subtitle)."""
    fig, (ax_nodes, ax_edges) = plt.subplots(
        1, 2, figsize=(15.5, 5.4), facecolor="white", gridspec_kw={"width_ratios": [1.0, 1.12], "wspace": 0.64}
    )

    node_items = sorted(gstats["nodes_by_label"].items(), key=lambda kv: kv[1])
    n_labels = [k for k, _ in node_items]
    n_vals = [v for _, v in node_items]
    n_colors = [LABEL_COLORS.get(k, DEFAULT_COLOR) for k in n_labels]

    bars_n = ax_nodes.barh(n_labels, n_vals, color=n_colors, height=0.66, alpha=0.88, edgecolor="none")
    ax_nodes.set_xscale("log")
    max_n = max(n_vals) if n_vals else 10
    ax_nodes.set_xlim(0.8, max_n * 8.0)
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
    ap.add_argument("--gif-output", type=Path, default=None, help="Optional 3D rotating hairball GIF output path (Pages-only, never committed)")
    ap.add_argument("--gif-only", action="store_true", help="Skip 2D PNGs and render only --gif-output")
    ap.add_argument("--gif-frames", type=int, default=80, help="Frame count for 3D rotating GIF (default: 80)")
    ap.add_argument("--gif-fps", type=int, default=16, help="Frames per second for 3D rotating GIF (default: 16)")
    ap.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: repo root)")
    ap.add_argument("--max-labels", type=int, default=8, help="Maximum hub labels to place on the 2D hairball network")
    ap.add_argument("--seed", type=int, default=42, help="Random seed for deterministic layout")
    ap.add_argument("--dpi", type=int, default=200, help="Output DPI for 2D PNGs")
    a = ap.parse_args(argv)

    us = _load_update_stats()
    gstats = us.compute_graph_stats(a.root)
    if not a.gif_only:
        hb = render_hairball(gstats, a.hairball_output, max_labels=a.max_labels, seed=a.seed, dpi=a.dpi)
        cp = render_composition(gstats, a.composition_output, dpi=a.dpi)
        print(
            f"Hairball saved -> {hb['output']} ({hb['network_nodes']} entities, {hb['network_edges']} pairs; "
            f"examples: {', '.join(hb['examples'])})\n"
            f"Composition saved -> {cp['output']} ({cp['total_nodes']} nodes, {cp['typed_biological_edges']} typed edges)"
        )
    if a.gif_output is not None:
        gf = render_hairball_3d_gif(gstats, a.gif_output, n_frames=a.gif_frames, fps=a.gif_fps, seed=a.seed)
        print(
            f"3D GIF saved -> {gf['output']} ({gf['size_bytes'] / (1024 * 1024):.2f} MB, "
            f"{gf['frames']} frames; Set 1: {', '.join(gf['set1'])}; Set 2: {', '.join(gf['set2'])})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
