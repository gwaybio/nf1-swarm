#!/usr/bin/env python3
"""Check that the tracked agent profile files and the live Hermes profiles agree.

    uv run python scripts/check_profiles.py          # repo checks + live checks on this machine
    uv run python scripts/check_profiles.py --repo   # repo checks only (what CI runs, via the test)

Rule behind it: every non-secret Hermes profile file is tracked in git under
.hermes/profiles/<agent>/, and the live file in ~/.hermes/profiles/<agent>/ is a symlink to it.
  - SOUL.md, gitconfig  -> the shared checkout (read-only for agents, changed by PR)
  - config.yaml, profile.yaml -> the agent-skills worktree (Hermes writes these; Milo's PR carries them)
Secrets (.env, auth) are never tracked. Exit status 1 when anything has drifted.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
AGENTS = ["graude", "dirk", "otto", "archie", "stan", "kim", "rey", "emily", "milo"]
SECRET = re.compile(r"(api[_-]?key|token|secret|password|bearer)\s*:\s*['\"]?[A-Za-z0-9_\-]{12,}|sk-[A-Za-z0-9]{10,}|ghp_[A-Za-z0-9]{10,}|xox[bp]-", re.I)
HARNESS = ".hermes/agentic_harness/skills"
READ_ONLY = ("SOUL.md", "gitconfig")        # come from the shared checkout
WRITABLE = ("config.yaml", "profile.yaml")  # come from the agent-skills worktree


def repo_problems(repo: Path = REPO) -> list[str]:
    out: list[str] = []
    for a in AGENTS:
        d = repo / ".hermes" / "profiles" / a
        for f in READ_ONLY + WRITABLE:
            if not (d / f).is_file():
                out.append(f"{a}: .hermes/profiles/{a}/{f} is missing")
        if not (d / "config.yaml").is_file():
            continue
        text = (d / "config.yaml").read_text()
        if SECRET.search(text):
            out.append(f"{a}: config.yaml contains something that looks like a secret")
        cfg = yaml.safe_load(text) or {}
        skills = cfg.get("skills", {}) or {}
        cd = str(skills.get("create_dir", ""))
        if not cd.endswith(f"{HARNESS}/agent_skills/{a}"):
            out.append(f"{a}: skills.create_dir must end with {HARNESS}/agent_skills/{a} (got {cd or 'unset'})")
        for e in skills.get("external_dirs") or []:
            if not str(e).endswith(f"{HARNESS}/role_skills/{a}"):
                out.append(f"{a}: skills.external_dirs entry {e} is not {HARNESS}/role_skills/{a}")
            elif not (repo / HARNESS / "role_skills" / a).is_dir():
                out.append(f"{a}: external_dirs names role_skills/{a}, which is not in the repo")
        if (d / "gitconfig").is_file():
            g = (d / "gitconfig").read_text()
            if f"name = {a.capitalize()} (nf1-swarm)" not in g or f"email = {a}@nf1-swarm.bot" not in g:
                out.append(f"{a}: gitconfig identity is not '{a.capitalize()} (nf1-swarm) <{a}@nf1-swarm.bot>'")
        if (d / "SOUL.md").is_file():
            for m in re.findall(r"role skill is `([^`]+)`", (d / "SOUL.md").read_text()):
                if not list((repo / HARNESS / "role_skills" / a).glob(f"{m}/SKILL.md")):
                    out.append(f"{a}: SOUL.md names role skill {m}, which does not exist under role_skills/{a}")
    return out


def live_problems() -> list[str]:
    home = Path(os.environ.get("NF1_PROFILES_DIR", Path.home() / ".hermes" / "profiles"))
    checkout = Path(os.environ.get("NF1_SHARED_CHECKOUT", Path.home() / "repos" / "nf1-swarm"))
    worktree = Path(os.environ.get("NF1_AGENT_WORKTREE", Path.home() / "repos" / "nf1-swarm-agent-skills"))
    out: list[str] = []
    for a in AGENTS:
        for f, base in [(f, checkout) for f in READ_ONLY] + [(f, worktree) for f in WRITABLE]:
            live = home / a / f
            want = (base / ".hermes" / "profiles" / a / f)
            if not live.is_symlink():
                out.append(f"{a}: live {f} is a plain file, not a link to {want}")
            elif live.resolve() != want.resolve():
                out.append(f"{a}: live {f} points to {live.resolve()}, expected {want}")
            elif not want.exists():
                out.append(f"{a}: live {f} points to {want}, which does not exist")
        env = home / a / ".env"
        if env.is_file():
            m = re.search(r"^GIT_CONFIG_GLOBAL=(.*)$", env.read_text(), re.M)
            if not m or Path(m.group(1).strip()) != home / a / "gitconfig":
                out.append(f"{a}: .env GIT_CONFIG_GLOBAL is {m.group(1).strip() if m else 'unset'}, expected {home / a / 'gitconfig'}")
        cfgp = home / a / "config.yaml"
        if cfgp.exists():
            skills = (yaml.safe_load(cfgp.read_text()) or {}).get("skills", {}) or {}
            for e in skills.get("external_dirs") or []:
                if not Path(e).is_dir():
                    out.append(f"{a}: skills.external_dirs entry {e} does not exist")
    return out


def main() -> int:
    problems = repo_problems()
    if "--repo" not in sys.argv:
        problems += live_problems()
    for p in problems:
        print("DRIFT:", p)
    print(f"{len(problems)} problem(s)" if problems else "profiles: tracked files and live profiles agree")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
