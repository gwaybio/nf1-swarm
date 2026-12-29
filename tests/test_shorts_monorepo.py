"""Offline tests for the shorts/ monorepo port and native assertions/ reader."""
import importlib
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SHORTS = REPO / "shorts"


def _import_shorts(name: str):
    if str(SHORTS) not in sys.path:
        sys.path.insert(0, str(SHORTS))
    mod = importlib.import_module(name)
    return importlib.reload(mod)


def test_shorts_layout_has_editorial_brief_and_no_agents_md():
    assert (SHORTS / "EDITORIAL_BRIEF.md").is_file()
    assert not (SHORTS / "AGENTS.md").exists()
    cli = SHORTS / "nf1-short"
    assert cli.is_file() and os.access(cli, os.X_OK)


def test_story_paths_auto_detect_repo_and_respect_env(tmp_path):
    with patch.dict(os.environ, {"NF1_SHORTS_HOME": str(tmp_path)}, clear=False):
        story = _import_shorts("story")
        assert story.ROOT == SHORTS
        assert story.REPO == REPO
        assert story.DATA_HOME == tmp_path


def test_evidence_lookup_reads_native_accepted_assertion_by_question_and_id():
    _import_shorts("story")
    evidence = _import_shorts("evidence")

    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("ORACLE_ASSERTIONS", None)

        by_id = evidence.lookup("A0001")
        assert "A0001" in by_id
        a1 = by_id["A0001"]
        assert a1["status"] == "accepted"
        assert a1["verdict"] == "supported"
        assert len(a1["claims"]) >= 2
        assert "C0013" in a1["claims"]
        assert len(a1["revision"]) == 40

        by_q = evidence.lookup(a1["questions"][0])
        assert list(by_q.keys()) == ["A0001"]

        # Non-matching question returns empty dict (falls back to claim search)
        assert evidence.lookup("Completely unrelated nonexistent NF1 query xyzzy") == {}


def test_evidence_lookup_examples_still_works():
    _import_shorts("story")
    evidence = _import_shorts("evidence")
    ex = evidence.lookup("How can NF1 affect learning?", examples=True)
    assert "local-learning" in ex
    assert ex["local-learning"]["status"] == "provisional"


def test_nf1_short_cli_help():
    res = subprocess.run(
        [sys.executable, str(SHORTS / "shorts.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert "--preview" in res.stdout
    assert "--draft" in res.stdout
