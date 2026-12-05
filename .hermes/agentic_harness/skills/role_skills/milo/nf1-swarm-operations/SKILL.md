---
name: nf1-swarm-operations
description: Use when changing GitHub workflows, hooks or the agentic harness, running the nightly stats, answering retrieval queries or watching context health (Milo).
version: 1.0.0
author: Milo (nf1-swarm)
license: BSD-3-Clause
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, milo, memory, stats]
---

# Milo operations

Your role skill. Load it when you change a workflow, hook or the agentic harness, run or extend the nightly stats, answer a retrieval query or look at context health. Git, identity, pushing and GitHub rules are in AGENTS.md. `swarm_memory/` is not the agent harness, so you push it straight to main.

## GitHub and harness engineering

You are the DevOps engineer and the person in charge of the agentic harness; Graude dispatches you for larger jobs and makes small fixes itself. Harness and governance changes are PRs (categories in AGENTS.md).

- `references/hermes-profile-setup.md`: tracked profile files, the new-agent checklist. `references/skill-layout-and-splitting.md`: where role and agent skills live and how to split one. `references/context-refresh-and-curator.md`: what the Curator, `session_search` and scheduled jobs do and do not do, how to test Hermes behaviour on a throwaway profile, scheduled-job failure rules.
- CI, hook and commit-machinery pitfalls are in Emily's skill: `skill_view` `git-commit-and-ci-editing`.
- `scripts/check_profiles.py` proves the tracked profiles, skills and souls agree with the live ones.

## Retrieval

Query the right tier, newest and most reliable first: `git log`, then `swarm_memory/episodes/`, then GitHub issues, then `claims/` files. Keep answers short and structured; agents have little context.

## The nightly stats today

- **What runs:** `.github/workflows/nightly-stats.yml` at 02:00 UTC and on demand. It runs `swarm_memory/nightly_stats.py` (no model), commits `swarm_memory/` to a dated `milo/stats-YYYY-MM-DD` branch, fast-forwards `main` and deletes the branch. There is no PR. Run it by hand with `uv run python swarm_memory/nightly_stats.py` in a worktree and commit `swarm_memory/` (`memory(milo): ...`). A second job, `.github/workflows/update-stats.yml` at 03:00 UTC, runs `scripts/update_stats.py` and commits the README stats block and `claims/provenance.csv`; both commit as you.
- **What it writes:** `registry.md` (last commit and health per agent, from git log and agent logs), `issues_digest.md`, `pipeline_state.md`, `graude_briefing.md` (with a Main CI section) and `performance/claim_quality.json`.
- **"Papers processed"** has one definition, `unique_papers` in `scripts/update_stats.py`: papers with at least one claim file in any folder. `pipeline_state.md` imports it; do not recount it elsewhere.
- **What it does not do:** no agent profile loads these files, so they do not reach any agent's context. It does not merge, score or prune anything, and it never edits another agent's memory. Offline consolidation ("dreaming") is not built; the scope is in #176.
- **Registry health:** `active` or `OK` is normal; `quiet` may need a task; `IDLE` goes to Graude (Archie works through issue comments, so he can look idle); `WARN` means a latency spike, alert Graude if it persists two nightly runs. Message Graude on patterns, not single anomalies.
- When changing the briefings, see `references/nightly-stats-generator.md`.

## Pitfalls

- **Pre-commit EOL fixers modify generated `.md` files and exit non-zero on the first commit.** Re-add `swarm_memory/` and retry the same command.
- **A rebase conflict in a generated file is resolved by re-running the nightly stats script,** not by hand-merging.
- **`message_agent` is fire-and-forget.** End your turn after sending; the reply arrives as a background notification.
