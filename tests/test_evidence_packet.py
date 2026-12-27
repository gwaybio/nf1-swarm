"""Reproducible retrieval probes, not scientific consensus tests."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def packet(*ids):
    return subprocess.run(
        [sys.executable, "scripts/evidence_packet.py", "--rev", "HEAD", *ids],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def test_claim_only_and_typed_evidence_from_pinned_commit():
    result = packet("C19683", "C18607", "C9834", "C18607")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert len(data["revision"]) == 40
    rows = {r["claim_id"]: r for r in data["claims"]}
    assert len(rows) == len(data["claims"])
    assert "C18608" in rows  # same publication, not another trial
    assert "13/16" in rows["C18607"]["source_quote"]
    assert "10/16" in rows["C18607"]["source_quote"]
    assert rows["C19683"].get("semantic_triple") is None
    assert "48 h" in rows["C9834"]["notes"]
    assert rows["C9834"]["claim_id"] in data["requested"]
    assert "C18608" not in data["requested"]
    assert result.stdout == packet("C9834", "C18607", "C19683").stdout


def test_missing_claim_aborts_without_partial_output():
    result = packet("C18607", "C999999999")
    assert result.returncode != 0 and not result.stdout
    assert "C999999999" in result.stderr
