"""Exercise prompt construction and evaluation, not model behavior in CI."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/attribution_probes.py"


def run(*args, data=""):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=data,
                          capture_output=True, text=True, check=False)


def test_blind_controls_and_fail_closed_scoring():
    result = run()
    assert result.returncode == 0, result.stderr
    probes = json.loads(result.stdout)
    assert len(probes) == 6
    assert all(set(r) == {"id", "statement", "passage"} for r in probes)
    assert len({r["passage"] for r in probes}) == 3
    assert run("--check", data="{}").returncode != 0
    answers: dict[str, object] = {row["id"]: True for row in probes}
    assert run("--check", data=json.dumps(answers)).returncode != 0
    for row in probes:
        answers[row["id"]] = row["id"] in {"a", "d", "e"}
    assert run("--check", data=json.dumps(answers)).returncode == 0
    answers["b"] = 0
    assert run("--check", data=json.dumps(answers)).returncode != 0
