"""Unit tests for claim_validator.py CLI --files / positional path filtering (issue #81)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import claim_validator as cv  # noqa: E402

REPO_ROOT = HARNESS_DIR.parent.parent
SAMPLE_VALID_CLAIM = sorted((REPO_ROOT / "claims" / "accepted").glob("*.json"))[0]


def _setup_claim_dirs(tmp_path: Path, monkeypatch):
    pending = tmp_path / "pending"
    secondary = tmp_path / "secondary"
    accepted = tmp_path / "accepted"
    rejected = tmp_path / "rejected"
    for d in (pending, secondary, accepted, rejected):
        d.mkdir()
    monkeypatch.setattr(cv, "PENDING_DIR", pending)
    monkeypatch.setattr(cv, "SECONDARY_DIR", secondary)
    monkeypatch.setattr(cv, "ACCEPTED_DIR", accepted)
    monkeypatch.setattr(cv, "REJECTED_DIR", rejected)
    return pending, accepted, rejected


def test_files_flag_validates_only_specified_files_and_skips_unrelated_broken(tmp_path, monkeypatch, capsys):
    pending, accepted, _ = _setup_claim_dirs(tmp_path, monkeypatch)

    good_claim = accepted / "C9999.json"
    shutil.copy(SAMPLE_VALID_CLAIM, good_claim)

    # Plant an unrelated broken claim in pending/
    broken_claim = pending / "P9999.json"
    broken_claim.write_text(json.dumps({"claim_id": "P9999"}))

    # Targeted run via --files passes and does not touch broken_claim
    rc = cv.main(["--files", str(good_claim)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "1 passed, 0 failed" in out
    assert "P9999.json" not in out

    # Full-corpus run (no args) still catches broken_claim
    rc_full = cv.main([])
    out_full = capsys.readouterr().out
    assert rc_full == 1
    assert "1 passed, 1 failed" in out_full
    assert "FAIL  P9999.json" in out_full


def test_file_alias_and_positional_paths(tmp_path, monkeypatch, capsys):
    _, accepted, _ = _setup_claim_dirs(tmp_path, monkeypatch)
    c1 = accepted / "C9001.json"
    c2 = accepted / "C9002.json"
    shutil.copy(SAMPLE_VALID_CLAIM, c1)
    shutil.copy(SAMPLE_VALID_CLAIM, c2)

    assert cv.main(["--file", str(c1)]) == 0
    assert "1 passed, 0 failed" in capsys.readouterr().out

    assert cv.main([str(c1), str(c2)]) == 0
    assert "2 passed, 0 failed" in capsys.readouterr().out

    # Duplicate path is deduplicated
    assert cv.main(["--files", str(c1), str(c1)]) == 0
    assert "1 passed, 0 failed" in capsys.readouterr().out


def test_files_flag_fails_on_invalid_or_missing_file(tmp_path, monkeypatch, capsys):
    pending, _, _ = _setup_claim_dirs(tmp_path, monkeypatch)
    broken = pending / "P8888.json"
    broken.write_text(json.dumps({"claim_id": "P8888"}))
    missing = tmp_path / "does_not_exist.json"

    assert cv.main(["--files", str(broken)]) == 1
    assert "0 passed, 1 failed" in capsys.readouterr().out

    assert cv.main(["--files", str(missing)]) == 1
    out = capsys.readouterr().out
    assert "File not found" in out
    assert "0 passed, 1 failed" in out
