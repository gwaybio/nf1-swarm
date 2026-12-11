"""approval_checker.get_driver reads NEO4J_URI and NEO4J_PASSWORD from the environment, with no default. Offline."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("approval_checker", ROOT / "scientific-governance" / "claim-validation-harness" / "approval_checker.py")
AC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(AC)


@pytest.mark.parametrize("missing", ["NEO4J_URI", "NEO4J_PASSWORD"])
def test_a_missing_variable_gives_no_driver_and_names_it(monkeypatch, capsys, missing):
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7688")
    monkeypatch.setenv("NEO4J_PASSWORD", "unused")
    monkeypatch.delenv(missing)
    assert AC.get_driver() is None
    assert missing in capsys.readouterr().err


def test_the_driver_gets_the_uri_and_password_from_the_environment(monkeypatch):
    seen = {}
    fake = type(sys)("neo4j")
    fake.GraphDatabase = type("G", (), {"driver": staticmethod(lambda uri, auth: seen.update(uri=uri, auth=auth) or "driver")})
    monkeypatch.setitem(sys.modules, "neo4j", fake)
    monkeypatch.setenv("NEO4J_URI", "bolt://example:1")
    monkeypatch.setenv("NEO4J_PASSWORD", "pw")
    assert AC.get_driver() == "driver" and seen == {"uri": "bolt://example:1", "auth": ("neo4j", "pw")}
