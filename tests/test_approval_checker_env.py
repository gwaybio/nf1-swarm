"""Offline unit tests for approval_checker LadybugDB path resolution, connection handling, and atomic snapshot writes."""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "approval_checker",
    ROOT / "scientific-governance" / "claim-validation-harness" / "approval_checker.py",
)
AC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(AC)


def test_missing_db_returns_none_and_warns(tmp_path, monkeypatch, capsys):
    missing = tmp_path / "does_not_exist.lbug"
    monkeypatch.delenv("NF1_LADYBUG_PATH", raising=False)
    assert AC.get_connection(missing) is None
    err = capsys.readouterr().err
    assert "not found" in err
    assert str(missing) in err


def test_env_var_overrides_default_db_path(tmp_path, monkeypatch):
    env_db = tmp_path / "env_graph.lbug"
    monkeypatch.setenv("NF1_LADYBUG_PATH", str(env_db))
    assert AC.resolve_db_path() == env_db

    explicit_db = tmp_path / "explicit.lbug"
    assert AC.resolve_db_path(explicit_db) == explicit_db


def test_default_db_path_when_env_unset(monkeypatch):
    monkeypatch.delenv("NF1_LADYBUG_PATH", raising=False)
    assert AC.resolve_db_path() == AC.DEFAULT_DB_PATH
    assert AC.DEFAULT_DB_PATH.name == "nf1_kg.lbug"


def test_get_connection_opens_ladybug_read_only(tmp_path, monkeypatch):
    db_file = tmp_path / "nf1_kg.lbug"
    db_file.write_bytes(b"placeholder")
    seen = {}

    class FakeDatabase:
        def __init__(self, path, read_only=False):
            seen["path"] = path
            seen["read_only"] = read_only

    class FakeConnection:
        def __init__(self, db):
            seen["db"] = db

    fake_lb = type(sys)("ladybug")
    fake_lb.Database = FakeDatabase
    fake_lb.Connection = FakeConnection
    monkeypatch.setitem(sys.modules, "ladybug", fake_lb)

    handle = AC.get_connection(db_file)
    assert handle is not None
    db, conn = handle
    assert isinstance(db, FakeDatabase)
    assert isinstance(conn, FakeConnection)
    assert seen["path"] == str(db_file)
    assert seen["read_only"] is True
    assert seen["db"] is db


def test_write_snapshot_atomically_writes_valid_json(tmp_path):
    target = tmp_path / "snapshots" / "snapshot_20261228.json"
    payload = {"seed_gene_nf1": {"description": "NF1", "count": 1, "expected_min": 1, "passed": True}}
    AC.write_snapshot_atomically(payload, target)
    assert target.exists()
    assert json.loads(target.read_text()) == payload
    # No stray temp files left beside the target
    assert list(target.parent.iterdir()) == [target]
