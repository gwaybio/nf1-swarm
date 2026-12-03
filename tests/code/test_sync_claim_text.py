"""plan() logic of scripts/sync_claim_text.py (no database)."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("sync_claim_text", Path(__file__).resolve().parents[2] / "scripts" / "sync_claim_text.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_only_accepted_nodes_with_different_text_change():
    files = {"C1": "new", "C2": "same", "C3": "x", "C4": "y"}
    live = {"C1": {"status": "accepted", "text": "old"}, "C2": {"status": "accepted", "text": "same"},
            "C3": {"status": "refuted", "text": "z"}}
    changes, missing, not_accepted = m.plan(files, live)
    assert changes == [("C1", "old", "new")] and missing == ["C4"] and not_accepted == ["C3"]


def test_load_files_keeps_accepted_only(tmp_path):
    (tmp_path / "a.json").write_text('{"claim_id":"C1","status":"accepted","claim_text":"t"}')
    (tmp_path / "b.json").write_text('{"claim_id":"C2","status":"rejected","claim_text":"u"}')
    assert m.load_files(tmp_path) == {"C1": "t"}
