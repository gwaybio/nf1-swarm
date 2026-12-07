"""The shared backfill machinery: a script can only change the keys it declares, writes only with --apply,
and never touches anything else. Offline.

Run:  uv run --extra dev pytest tests/code/test_backfill_common.py -q
"""
import json

import pytest
from backfill_support import load_script, read, tree

common = load_script("common")


def bump(claim, ctx):
    claim["x"] = claim.get("x", 0) + 1
    return claim, [{"field": "x", "message": "bumped"}]


def test_a_dry_run_writes_nothing(tmp_path, capsys):
    root = tree(tmp_path, **{"pending/a": {"x": 1}})
    common.run_backfill("t", bump, ["x"], ["x"], argv=[], claims_dir=root, reports_dir=tmp_path / "r")
    assert read(root, "pending/a") == {"x": 1} and not (tmp_path / "r").exists()
    assert "1 changed (dry run" in capsys.readouterr().out


def test_apply_writes_the_change_a_report_and_before_after_counts(tmp_path, capsys):
    root = tree(tmp_path, **{"pending/a": {"x": 1}, "pending/b": {"y": 2}})
    common.run_backfill("t", bump, ["x"], ["x"], argv=["--apply"], claims_dir=root, reports_dir=tmp_path / "r")
    assert read(root, "pending/a") == {"x": 2} and read(root, "pending/b") == {"x": 1, "y": 2}
    report = json.loads((tmp_path / "r" / "t.json").read_text())
    assert [c["file"].split("/")[-1] for c in report["changed"]] == ["a.json", "b.json"]
    assert report["counts"]["x"] == {"before": 1, "after": 2} and len(report["notes"]) == 2
    assert "x" in capsys.readouterr().out


def test_a_change_outside_the_declared_keys_stops_the_run_before_anything_is_written(tmp_path):
    root = tree(tmp_path, **{"pending/a": {"x": 1, "y": 2}})

    def sneaky(claim, ctx):
        claim["y"] = 3
        return claim, []
    with pytest.raises(SystemExit, match=r"outside its declared"):
        common.run_backfill("t", sneaky, ["x"], ["x"], argv=["--apply"], claims_dir=root, reports_dir=tmp_path / "r")
    assert read(root, "pending/a") == {"x": 1, "y": 2}


def test_removing_a_key_counts_as_a_change_of_that_key():
    assert common.changed_keys({"a": 1, "b": 2}, {"a": 1}) == ["b"]
    assert common.changed_keys({"a": None}, {}) == ["a"]
    assert common.changed_keys({"a": 1}, {"a": 1}) == []
