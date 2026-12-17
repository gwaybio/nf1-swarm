"""Unit tests for scripts/plot_graph_overview.py (docs/graph_overview.png generator).

Run:
  uv run --extra dev --extra docs pytest tests/code/test_plot_graph_overview.py -q
"""
from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")
pytest.importorskip("networkx")

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("plot_graph_overview", ROOT / "scripts" / "plot_graph_overview.py")
PG = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PG)


@pytest.fixture()
def mini_root(tmp_path: Path) -> Path:
    for sub in ("accepted", "rejected", "pending"):
        (tmp_path / "claims" / sub).mkdir(parents=True)
    for f in sorted((ROOT / "claims" / "accepted").glob("*.json"))[:6]:
        shutil.copy(f, tmp_path / "claims" / "accepted" / f.name)
    shutil.copytree(ROOT / "knowledge_graph" / "seeds", tmp_path / "knowledge_graph" / "seeds")
    return tmp_path


def test_build_bio_network_and_layout_deterministic(mini_root: Path):
    us = PG._load_update_stats()
    gstats = us.compute_graph_stats(mini_root)
    G = PG.build_bio_network(gstats)
    assert len(G) >= 10
    assert G.number_of_edges() >= 10
    assert "NCBIGene:4763" in G
    assert G.nodes["NCBIGene:4763"]["display_name"] == "NF1"

    pos1 = PG.compute_layout(G, seed=42)
    pos2 = PG.compute_layout(G, seed=42)
    assert set(pos1) == set(pos2) == set(G.nodes())
    for k in pos1:
        assert float(pos1[k][0]) == pytest.approx(float(pos2[k][0]))
        assert float(pos1[k][1]) == pytest.approx(float(pos2[k][1]))


def test_render_hairball_and_composition_write_valid_pngs(mini_root: Path, tmp_path: Path):
    hb = tmp_path / "graph_hairball.png"
    cp = tmp_path / "graph_composition.png"
    rc = PG.main([
        "--root", str(mini_root),
        "--hairball-output", str(hb),
        "--composition-output", str(cp),
        "--dpi", "100",
    ])
    assert rc == 0
    for out in (hb, cp):
        assert out.exists()
        data = out.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert len(data) > 5_000
