"""knowledge_graph/seeds/bootstrap.py: order, stop on error, no default credentials. Offline: the builder is a stub.

Run:  uv run --extra dev pytest tests/code/test_bootstrap.py -q
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("bootstrap", ROOT / "knowledge_graph" / "seeds" / "bootstrap.py")
BOOT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(BOOT)


class Builder:
    def __init__(self, codes=(0, 0), boom=None):
        self.calls, self.codes, self.boom = [], list(codes), boom

    def main(self, argv):
        self.calls.append(argv)
        if self.boom and len(self.calls) == 1:
            raise self.boom
        return self.codes[len(self.calls) - 1]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7688")
    monkeypatch.setenv("NEO4J_PASSWORD", "unused")


def test_runs_the_schema_then_the_builder_and_no_migration(env):
    b = Builder()
    BOOT.main(b)
    assert b.calls == [["--schema-only"], ["--apply"]]


def test_a_failing_schema_step_stops_before_the_build(env):
    b = Builder(codes=(1, 0))
    with pytest.raises(SystemExit):
        BOOT.main(b)
    assert b.calls == [["--schema-only"]]


def test_an_error_is_not_swallowed(env):
    b = Builder(boom=RuntimeError("constraint failed"))
    with pytest.raises(RuntimeError):
        BOOT.main(b)


def test_a_failing_build_exits_non_zero(env):
    with pytest.raises(SystemExit) as e:
        BOOT.main(Builder(codes=(0, 1)))
    assert "build failed" in str(e.value)


@pytest.mark.parametrize("missing", ["NEO4J_URI", "NEO4J_PASSWORD"])
def test_a_missing_variable_exits_before_any_builder_call(env, monkeypatch, missing):
    monkeypatch.delenv(missing)
    b = Builder()
    with pytest.raises(SystemExit) as e:
        BOOT.main(b)
    assert missing in str(e.value) and b.calls == []


def test_the_bootstrap_has_no_default_password_or_uri_and_does_not_replay_migrations():
    src = (ROOT / "knowledge_graph" / "seeds" / "bootstrap.py").read_text()
    assert "nf1swarm" not in src and "bolt://localhost:7687" not in src.replace("live port 7687", "") and "MIGRATIONS_DIR" not in src
