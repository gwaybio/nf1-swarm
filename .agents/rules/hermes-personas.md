---
description: Bridge Antigravity (agy, IDE, /swarm) to nf1-swarm's Hermes personas, souls, and role skills.
---

# Hermes Personas & Swarm Bridge for Antigravity

This repository's canonical agent definitions live in `.hermes/` and `AGENTS.md`. Never duplicate `SOUL.md` or role skills into `.agents/`; always read the live files in `.hermes/` so Hermes and Antigravity stay in sync.

## Available Personas

| Agent | Role | Soul (`SOUL.md`) | Role Skill |
|---|---|---|---|
| `graude` | Orchestrator | `.hermes/profiles/graude/SOUL.md` | `nf1-swarm-orchestration` |
| `dirk` | Literature extraction (FETA Stage 1) | `.hermes/profiles/dirk/SOUL.md` | `nf1-extract-claims` |
| `otto` | Ontology / CURIE grounding (FETA Stage 2) | `.hermes/profiles/otto/SOUL.md` | `nf1-ground-claims` |
| `archie` | Deep fact-checking | `.hermes/profiles/archie/SOUL.md` | `nf1-verify-claims` |
| `stan` | Publication bias & confidence scoring | `.hermes/profiles/stan/SOUL.md` | `nf1-score-confidence` |
| `rey` | PI-level claim curation | `.hermes/profiles/rey/SOUL.md` | `nf1-curate-claims` |
| `kim` | Neo4j knowledge graph migrations & writes | `.hermes/profiles/kim/SOUL.md` | `nf1-graph-migrations` |
| `emily` | Scientific infra, validators, seeds | `.hermes/profiles/emily/SOUL.md` | `git-commit-and-ci-editing` |
| `milo` | GitHub / DevOps / `swarm_memory/` | `.hermes/profiles/milo/SOUL.md` | `nf1-swarm-operations` |

## How to Invoke a Persona in Antigravity

When the user asks you to act as one of these agents (e.g., "run as Dirk") or to `/swarm` with them:

1. **Read the soul:** Load `.hermes/profiles/<agent>/SOUL.md` and follow its role boundaries and rules.
2. **Load the role skill:** Activate the agent's role skill (registered via `.agents/skills.json` from `.hermes/agentic_harness/skills/role_skills/<agent>/`).
3. **Follow `AGENTS.md`:**
   - Use `uv run python <script>` (never bare `python3`).
   - Respect PR-only paths (`AGENTS.md`, `.hermes/`, `scientific-governance/` rules/harness/snapshots, `claims/schema.json`, `.github/CODEOWNERS`).
   - If committing as a bot persona, use `scripts/new_worktree.sh <agent> <branch>` (or set `GIT_AUTHOR_NAME`/`EMAIL` and `GIT_COMMITTER_NAME`/`EMAIL` from `.hermes/profiles/<agent>/gitconfig`) and include `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.
4. **Swarm coordination:**
   - When coordinating inside an Antigravity `/swarm` or subagent session, pass briefs and handoffs via Antigravity's swarm board / subagent messaging instead of Hermes `message_agent`.
   - Still post `[AgentName]` `STATUS:`, `BLOCKER:`, or `QUESTION:` comments on the relevant GitHub issue as the durable audit trail (without `@`-tagging anyone).
