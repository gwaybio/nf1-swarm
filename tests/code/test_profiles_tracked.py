"""Tracked agent profile files must agree with each other (drift guard; live-machine checks are in scripts/check_profiles.py)."""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_profiles", REPO / "scripts" / "check_profiles.py")
assert spec is not None and spec.loader is not None
check_profiles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_profiles)


def test_tracked_profiles_are_complete_and_consistent():
    assert check_profiles.repo_problems(REPO) == []


def test_secret_pattern_catches_a_key():
    assert check_profiles.SECRET.search("api_key: abcdefghijklmnopqrstuv")
    assert not check_profiles.SECRET.search("terminal:\n  cwd: /home/gway/repos/nf1-swarm")
