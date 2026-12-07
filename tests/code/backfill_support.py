"""Helpers for the backfill script tests: import a script from scripts/backfill and build a tmp claims tree."""
import importlib.util
import json
import sys
from pathlib import Path

BACKFILL = Path(__file__).parent.parent.parent / "scripts" / "backfill"
sys.path.insert(0, str(BACKFILL))


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, BACKFILL / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tree(tmp_path, **claims):
    """claims: {"pending/a": {...}} written under tmp_path/claims/<folder>/<name>.json. Returns the claims dir."""
    root = tmp_path / "claims"
    for key, claim in claims.items():
        folder, name = key.split("/")
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / f"{name}.json").write_text(json.dumps(claim, indent=2) + "\n")
    return root


def read(root, key):
    folder, name = key.split("/")
    return json.loads((root / folder / f"{name}.json").read_text())
