"""nightly_stats must fail loudly when gh fails: a swallowed failure once gave a briefing with
'0 issues' for days (GH_TOKEN never set in Actions)."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "swarm_memory"))
import nightly_stats as md  # noqa: E402


def fake_run(returncode, stdout="", stderr=""):
    return lambda *a, **k: subprocess.CompletedProcess(a[0], returncode, stdout, stderr)


def test_gh_failure_raises_not_empty(monkeypatch):
    monkeypatch.setattr(md.subprocess, "run", fake_run(4, stderr="set the GH_TOKEN environment variable"))
    with pytest.raises(RuntimeError, match="GH_TOKEN"):
        md._gh_open_issues()
    with pytest.raises(RuntimeError, match="GH_TOKEN"):
        md._main_ci_runs()


def test_unparseable_gh_output_raises(monkeypatch):
    monkeypatch.setattr(md.subprocess, "run", fake_run(0, stdout="not json"))
    with pytest.raises(ValueError):
        md._gh_open_issues()


def test_issues_parsed(monkeypatch):
    monkeypatch.setattr(md.subprocess, "run", fake_run(0, stdout='[{"number": 5, "title": "t"}]'))
    assert md._gh_open_issues()[0]["number"] == 5


def runs(*conclusions):
    return [{"conclusion": c, "headSha": f"{i:07d}", "createdAt": ""} for i, c in enumerate(conclusions)]


def test_ci_section_red_counts_consecutive_failures():
    text = "".join(md._main_ci_section(runs("failure", "failure", "success", "failure")))
    assert "MAIN CI IS RED: 2 consecutive" in text


def test_ci_section_green():
    assert "main CI green" in "".join(md._main_ci_section(runs("success", "failure")))


def test_ci_section_ignores_in_progress_runs():
    text = "".join(md._main_ci_section(runs("", "success")))   # newest still running
    assert "green" in text and "0000000" not in text
