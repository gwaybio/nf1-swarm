#!/usr/bin/env python3
"""Check that the tracked agent profile files and the live Hermes profiles agree.

    uv run python scripts/check_profiles.py          # repo checks + live checks on this machine
    uv run python scripts/check_profiles.py --repo   # repo checks only (what CI runs, via the test)

Rule behind it: every non-secret Hermes profile file is tracked in git under
.hermes/profiles/<agent>/, and the live file in ~/.hermes/profiles/<agent>/ is a symlink to it.
  - SOUL.md, gitconfig  -> the shared checkout (read-only for agents, changed by PR)
  - config.yaml, profile.yaml -> the agent-skills worktree (Hermes writes these; Milo's PR carries them)
Every agent has the same config.yaml apart from the model, the two skill paths and Rey's browser setting;
every agent has a role skill, named in its SOUL.md and locked so only a PR changes it.
Secrets (.env, auth) are never tracked. Exit status 1 when anything has drifted.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
AGENTS = ["graude", "dirk", "otto", "archie", "stan", "kim", "rey", "emily", "milo"]
SECRET = re.compile(r"(api[_-]?key|token|secret|password|bearer)\s*:\s*['\"]?[A-Za-z0-9_\-]{12,}|sk-[A-Za-z0-9]{10,}|ghp_[A-Za-z0-9]{10,}|xox[bp]-", re.I)
HARNESS = ".hermes/agentic_harness/skills"
# Settings that may differ between agents; everything else in config.yaml must be identical for all nine.
MAY_DIFFER = {"model.default", "skills.create_dir", "browser.use_real_profile"}
READ_ONLY = ("SOUL.md", "gitconfig")        # come from the shared checkout
WRITABLE = ("config.yaml", "profile.yaml")  # come from the agent-skills worktree


def _flat(d: dict, pre: str = "") -> dict:
    out: dict = {}
    for k, v in d.items():
        out.update(_flat(v, f"{pre}{k}.") if isinstance(v, dict) else {pre + k: repr(v)})
    return out


def repo_problems(repo: Path = REPO) -> list[str]:
    out: list[str] = []
    flats: dict[str, dict] = {}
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
        flats[a] = _flat(cfg)
        skills = cfg.get("skills", {}) or {}
        cd = str(skills.get("create_dir", ""))
        if not cd.endswith(f"{HARNESS}/agent_skills/{a}"):
            out.append(f"{a}: skills.create_dir must end with {HARNESS}/agent_skills/{a} (got {cd or 'unset'})")
        ext = [str(e) for e in skills.get("external_dirs") or []]
        if len(ext) != 1 or not ext[0].endswith(f"{HARNESS}/role_skills"):
            out.append(f"{a}: skills.external_dirs must be exactly [<shared checkout>/{HARNESS}/role_skills] so every agent can read every role skill (got {ext})")
        if not list((repo / HARNESS / "role_skills" / a).glob("*/SKILL.md")):
            out.append(f"{a}: no role skill under {HARNESS}/role_skills/{a}/")
        if (d / "gitconfig").is_file():
            g = (d / "gitconfig").read_text()
            if f"name = {a.capitalize()} (nf1-swarm)" not in g or f"email = {a}@nf1-swarm.bot" not in g:
                out.append(f"{a}: gitconfig identity is not '{a.capitalize()} (nf1-swarm) <{a}@nf1-swarm.bot>'")
        if (d / "SOUL.md").is_file():
            named = re.findall(r"role skill is `([^`]+)`", (d / "SOUL.md").read_text())
            if not named:
                out.append(f"{a}: SOUL.md does not name the agent's role skill")
            for m in named:
                if not list((repo / HARNESS / "role_skills" / a).glob(f"{m}/SKILL.md")):
                    out.append(f"{a}: SOUL.md names role skill {m}, which does not exist under role_skills/{a}")
    # behaviour must be the same for every agent
    if len(flats) == len(AGENTS):
        for k in sorted(set().union(*flats.values()) - MAY_DIFFER):
            vals = {flats[a].get(k, "<unset>") for a in AGENTS}
            if len(vals) > 1:
                out.append(f"config.yaml setting {k} differs between agents ({sorted(vals)[:3]}); only {sorted(MAY_DIFFER)} may")
    return out


SKILL_PATH = re.compile(r"`((?:scripts|literature|knowledge_graph|scientific-governance|claims|docs|tests|swarm_memory|\.github|\.hermes|references)/[^`\s]*)")
NOT_TRACKED = ("literature/paywalled_pdfs/",)  # exists on the machine, gitignored


def skill_path_problems(repo: Path = REPO) -> list[str]:
    """Every repo path or references/ file a skill names in backticks must exist (rename and deletion drift)."""
    out: list[str] = []
    root = repo / HARNESS
    for md in sorted(root.rglob("*.md")):
        skill = next((p for p in md.parents if (p / "SKILL.md").exists() and root in p.parents), None)
        for n, line in enumerate(md.read_text().splitlines(), 1):
            for m in SKILL_PATH.finditer(line):
                t = m.group(1).rstrip(".,;:)")
                if not t or t == "references/" or any(c in t for c in "<*{$#") or t.startswith(NOT_TRACKED):
                    continue
                target = (skill / t) if t.startswith("references/") and skill else (repo / t)
                if not target.exists():
                    out.append(f"{md.relative_to(repo)}:{n}: names {t}, which does not exist")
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
        usage = home / a / "skills" / ".usage.json"
        role_dir = checkout / HARNESS / "role_skills" / a
        names = [re.search(r"^name:\s*(\S+)", p.read_text(), re.M) for p in role_dir.glob("*/SKILL.md")]
        try:
            rec = json.loads(usage.read_text()) if usage.is_file() else {}
        except ValueError:
            rec = {}
        for m in filter(None, names):
            if not (rec.get(m.group(1)) or {}).get("locked"):
                out.append(f"{a}: role skill {m.group(1)} is not locked (`hermes -p {a} curator lock {m.group(1)}`): an agent could patch it in the shared checkout")
        cfgp = home / a / "config.yaml"
        if cfgp.exists():
            skills = (yaml.safe_load(cfgp.read_text()) or {}).get("skills", {}) or {}
            for e in skills.get("external_dirs") or []:
                if not Path(e).is_dir():
                    out.append(f"{a}: skills.external_dirs entry {e} does not exist")
    return out


def main() -> int:
    problems = repo_problems() + skill_path_problems()
    if "--repo" not in sys.argv:
        problems += live_problems()
    for p in problems:
        print("DRIFT:", p)
    print(f"{len(problems)} problem(s)" if problems else "profiles: tracked files and live profiles agree")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
