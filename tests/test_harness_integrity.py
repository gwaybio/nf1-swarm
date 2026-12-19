"""Deterministic integrity tests for the agentic harness (.hermes/, AGENTS.md, .agents/).

Catches broken YAML frontmatter, dangling `references/*.md` pointers after skill splits or
renames, missing `.hermes/...` paths, and runaway bloat in hot-path role skills.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = REPO_ROOT / ".hermes" / "agentic_harness" / "skills"
PROFILES_ROOT = REPO_ROOT / ".hermes" / "profiles"

REL_REF_RE = re.compile(r"(?<![A-Za-z0-9_/-])references/[A-Za-z0-9_.-]+\.md\b")
REPO_HERMES_MD_RE = re.compile(r"\.hermes/[A-Za-z0-9_./-]+\.md\b")

HOT_PATH_SKILLS = (
    SKILLS_ROOT / "role_skills" / "dirk" / "nf1-extract-claims" / "SKILL.md",
    SKILLS_ROOT / "role_skills" / "otto" / "nf1-ground-claims" / "SKILL.md",
    SKILLS_ROOT / "role_skills" / "rey" / "nf1-curate-claims" / "SKILL.md",
    SKILLS_ROOT / "role_skills" / "graude" / "nf1-swarm-orchestration" / "SKILL.md",
)
MAX_HOT_PATH_SKILL_CHARS = 16_000


def _parse_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path}: missing opening YAML frontmatter delimiter"
    end = text.find("\n---\n", 4)
    assert end != -1, f"{path}: missing closing YAML frontmatter delimiter"
    data = yaml.safe_load(text[4:end])
    assert isinstance(data, dict), f"{path}: frontmatter did not parse to a mapping"
    return data


def test_all_skill_frontmatter_valid():
    skill_files = sorted(SKILLS_ROOT.rglob("SKILL.md"))
    assert len(skill_files) >= 8, f"Expected >= 8 SKILL.md files, found {len(skill_files)}"
    for path in skill_files:
        fm = _parse_frontmatter(path)
        assert isinstance(fm.get("name"), str) and fm["name"].strip(), f"{path}: missing name"
        assert isinstance(fm.get("description"), str) and fm["description"].strip(), (
            f"{path}: missing description"
        )


def test_all_skill_reference_links_exist():
    missing: list[str] = []
    for skill_md in sorted(SKILLS_ROOT.rglob("SKILL.md")):
        skill_dir = skill_md.parent
        text = skill_md.read_text(encoding="utf-8")
        # Strip full repo-relative .hermes/... paths first so we only check local references/
        stripped = REPO_HERMES_MD_RE.sub("", text)
        for rel in sorted(set(REL_REF_RE.findall(stripped))):
            if not (skill_dir / rel).is_file():
                missing.append(f"{skill_md.relative_to(REPO_ROOT)} -> {rel}")
    assert not missing, f"Broken local reference link(s):\n" + "\n".join(missing)


def test_all_repo_relative_hermes_doc_paths_exist():
    doc_files = (
        [REPO_ROOT / "AGENTS.md"]
        + sorted((REPO_ROOT / ".agents").rglob("*.md"))
        + sorted(PROFILES_ROOT.rglob("SOUL.md"))
        + sorted(SKILLS_ROOT.rglob("*.md"))
    )
    missing: list[str] = []
    for doc in doc_files:
        text = doc.read_text(encoding="utf-8")
        for rel in sorted(set(REPO_HERMES_MD_RE.findall(text))):
            if "<" in rel or "*" in rel:
                continue
            if not (REPO_ROOT / rel).is_file():
                missing.append(f"{doc.relative_to(REPO_ROOT)} -> {rel}")
    assert not missing, f"Broken .hermes doc path(s):\n" + "\n".join(missing)


def test_hot_path_skills_within_size_ceiling():
    over = []
    for path in HOT_PATH_SKILLS:
        assert path.is_file(), f"Missing hot-path skill: {path}"
        size = len(path.read_text(encoding="utf-8"))
        if size > MAX_HOT_PATH_SKILL_CHARS:
            over.append(f"{path.relative_to(REPO_ROOT)}: {size} chars > {MAX_HOT_PATH_SKILL_CHARS}")
    assert not over, "Hot-path skill(s) exceeded size ceiling:\n" + "\n".join(over)
