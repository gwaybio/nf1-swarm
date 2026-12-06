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


def test_every_agent_has_the_same_behaviour_settings():
    problems = [p for p in check_profiles.repo_problems(REPO) if "differs between agents" in p]
    assert problems == []


def test_a_differing_setting_is_reported(tmp_path):
    import shutil
    shutil.copytree(REPO / ".hermes", tmp_path / ".hermes")
    cfg = tmp_path / ".hermes" / "profiles" / "dirk" / "config.yaml"
    cfg.write_text(cfg.read_text() + "agent:\n  max_turns: 150\n")
    assert any("agent.max_turns" in p for p in check_profiles.repo_problems(tmp_path))


def test_skills_name_only_paths_that_exist():
    assert check_profiles.skill_path_problems(REPO) == []


def test_a_dead_skill_path_is_reported(tmp_path):
    skill = tmp_path / ".hermes" / "agentic_harness" / "skills" / "role_skills" / "x" / "s"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("See `scripts/does_not_exist.py` and `references/missing.md`.\n")
    problems = check_profiles.skill_path_problems(tmp_path)
    assert len(problems) == 2


def test_every_soul_points_to_agents_md():
    """A Bot Chat whose working directory is not the repository never loads AGENTS.md, so each soul must tell the agent to read it."""
    root = Path(__file__).resolve().parents[2]
    souls = sorted((root / ".hermes" / "profiles").glob("*/SOUL.md"))
    assert len(souls) == 9
    for soul in souls:
        assert "~/repos/nf1-swarm/AGENTS.md" in soul.read_text(), f"{soul.parent.name}: soul has no pointer to AGENTS.md"
