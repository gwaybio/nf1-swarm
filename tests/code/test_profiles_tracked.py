"""Tracked agent profile files must agree with each other (drift guard; live-machine checks are in scripts/check_profiles.py)."""
import importlib.util
import re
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


AGENTS_PATH = "~/repos/nf1-swarm/AGENTS.md"
READS_AGENTS = re.compile(r"\bread\s+`?" + re.escape(AGENTS_PATH), re.I)
# A negator, then up to four plain words (no punctuation, so "If it is not, read ..." stays valid), then "read".
NEGATED_READ = re.compile(r"\b(?:not|never|don't|dont)(?:\s+\w+){0,4}?\s+read\s+`?" + re.escape(AGENTS_PATH), re.I)


def soul_tells_agent_to_read_agents_md(text: str) -> bool:
    """True when the Rules section has a line that orders the read, before work begins, and does not negate it."""
    rules = text.split("## Rules", 1)[1] if "## Rules" in text else ""
    return any(
        READS_AGENTS.search(line) and not NEGATED_READ.search(line) and re.search(r"before|first", line, re.I)
        for line in rules.splitlines()
    )


def test_every_soul_tells_the_agent_to_read_agents_md():
    """A Bot Chat whose working directory is not the repository never loads AGENTS.md, so each soul must order the read."""
    profiles = REPO / ".hermes" / "profiles"
    assert sorted(p.parent.name for p in profiles.glob("*/SOUL.md")) == sorted(check_profiles.AGENTS)
    for agent in check_profiles.AGENTS:
        text = (profiles / agent / "SOUL.md").read_text()
        assert soul_tells_agent_to_read_agents_md(text), f"{agent}: soul does not order a read of {AGENTS_PATH} before work"


def test_the_agents_md_check_rejects_an_inverted_or_missing_instruction():
    ok = "## Rules\n\n- Before anything else, check AGENTS.md is in your prompt. If it is not, read `~/repos/nf1-swarm/AGENTS.md` first.\n"
    assert soul_tells_agent_to_read_agents_md(ok)
    assert not soul_tells_agent_to_read_agents_md(ok.replace("read `", "do not read `"))
    assert not soul_tells_agent_to_read_agents_md(ok.replace("read `", "never read `"))
    for gap in ("do not ever read `", "never ever read `", "do not under any circumstances read `", "don't read `"):
        assert not soul_tells_agent_to_read_agents_md(ok.replace("read `", gap)), gap
    assert not soul_tells_agent_to_read_agents_md("Mention of `~/repos/nf1-swarm/AGENTS.md` only.\n")
    assert not soul_tells_agent_to_read_agents_md(ok.replace("## Rules", "## Other"))
