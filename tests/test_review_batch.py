"""The review gate checks coverage, never the correctness of scientific judgments."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parents[1] / "scripts" / "check_review_batch.py"


def run(review):
    return subprocess.run(
        [sys.executable, str(GATE), "A", "B"], input=review,
        capture_output=True, text=True, check=False,
    )


A = {"id": "A", "decision": "accept", "reason": "Assessor matches the source"}
B = {"id": "B", "decision": "reject", "reason": "Swapped groups"}


def test_accounted_for_not_all_accepted():
    assert run(json.dumps([B, A])).returncode == 0


@pytest.mark.parametrize("rows", [[A], [A, A], [A, B, B], [A, B, dict(B, id="C")],
                                  [A, dict(B, decision="hold")], [A, dict(B, reason=" ")],
                                  [A, dict(B, decision="done")], [A, {}], [A, None]])
def test_block_incomplete_or_ambiguous(rows):
    assert run(json.dumps(rows)).returncode != 0


def test_reject_malformed_and_duplicate_keys():
    assert run("exit 0").returncode != 0
    assert run(json.dumps([A, B]).replace('"id": "B"', '"id":"A","id":"B"')).returncode != 0
