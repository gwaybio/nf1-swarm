#!/usr/bin/env python3
"""Remove graph_representation from every claim (issue 186, decision (g); DESIGN.md A7).

A claim without a semantic_triple is a claim without a triple: the field that said "claim_only" is gone.
Before removing it the script checks that every claim marked claim_only has a null semantic_triple and
non-empty related_nodes, and reports any that does not.

Usage: uv run python scripts/backfill/backfill_graph_representation.py [--apply]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import run_backfill  # noqa: E402


def transform(claim, ctx):
    notes = []
    mode = claim.pop("graph_representation", None)
    if mode == "claim_only" and (claim.get("semantic_triple") is not None or not claim.get("related_nodes")):
        notes.append({"field": "graph_representation", "message": "was claim_only but has a triple or no related_nodes"})
    if mode == "direct_edge" and claim.get("semantic_triple") is None:
        notes.append({"field": "graph_representation", "message": "was direct_edge but has no triple"})
    return claim, notes


if __name__ == "__main__":
    run_backfill("backfill_graph_representation", transform, touches=["graph_representation"], fields=["graph_representation"],
                 counts={"has no triple": lambda c: c.get("semantic_triple") is None})
