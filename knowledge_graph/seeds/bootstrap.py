#!/usr/bin/env python3
"""Bootstrap the NF1-Swarm Neo4j knowledge graph on an empty or scratch instance.

Runs, in order, and stops at the first error:
  1. the schema files, knowledge_graph/schema/*.cypher (constraints, indexes), as scripts/build_graph.py --schema-only;
  2. the builder, scripts/build_graph.py --apply: the seeds and the accepted claim files, committed in one transaction
     only when every check passes.
The frozen migrations are not replayed: the builder replaces them (issue 218, step 2).

    NEO4J_URI=bolt://localhost:7688 NEO4J_PASSWORD=... uv run python knowledge_graph/seeds/bootstrap.py

NEO4J_URI and NEO4J_PASSWORD come from the environment and have no default; with either missing nothing is done.
The builder's guard applies: on the live port 7687 the run also needs NF1_BUILD_LIVE=1.
"""
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def load_builder():
    spec = importlib.util.spec_from_file_location("build_graph", ROOT / "scripts" / "build_graph.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(builder=None):
    missing = [v for v in ("NEO4J_URI", "NEO4J_PASSWORD") if not os.environ.get(v)]
    if missing:
        sys.exit(f"{' and '.join(missing)} must be set in the environment; there is no default. Nothing was done.")
    builder = builder or load_builder()
    for step, argv in (("schema", ["--schema-only"]), ("build", ["--apply"])):
        print(f"bootstrap: {step}")
        code = builder.main(argv)
        if code:
            sys.exit(f"bootstrap: {step} failed (exit {code}); stopping.")
    print("Bootstrap complete.")


if __name__ == "__main__":
    main()
