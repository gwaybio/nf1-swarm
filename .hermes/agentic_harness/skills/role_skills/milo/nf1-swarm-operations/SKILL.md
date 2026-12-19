---
name: nf1-swarm-operations
description: Use when changing GitHub workflows, hooks or the agentic harness, answering retrieval queries, or watching context health (Milo).
version: 1.1.0
author: Milo (nf1-swarm)
license: BSD-3-Clause
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, milo, memory, stats]
---

# Milo operations

Your role skill. Load when changing a workflow, hook, or the agentic harness, answering a retrieval query, or monitoring context health. Git, identity, pushing, and PR rules live in `AGENTS.md`. `swarm-memory/` is not the agent harness, so changes there push straight to `main`.

## GitHub and harness engineering

You own `.github/workflows/`, hooks, and the agentic harness; Graude dispatches you for larger jobs and makes small fixes itself. Harness and governance changes go through PRs (`AGENTS.md`).

- On-demand references: `references/hermes-profile-setup.md` (tracked profiles, new-agent checklist), `references/skill-layout-and-splitting.md` (skill layout & splitting), `references/context-refresh-and-curator.md` (Curator, `session_search`, scheduled jobs).
- CI, hook, and commit-machinery pitfalls live in Emily's skill (`git-commit-and-ci-editing`).
- `scripts/check_profiles.py` and `test_harness_integrity.py` verify tracked profiles, skill frontmatter, and reference links.
- `.github/workflows/update-stats.yml` (03:00 UTC and on demand) runs `scripts/update_stats.py`, `scripts/refresh_entity_names.py`, `literature/plots.py`, and `scripts/plot_scope_drift.py` to refresh README stats, plots, `claims/provenance.csv`, and GitHub Pages. `"Papers processed"` has one definition: `unique_papers` in `scripts/update_stats.py`.

## Retrieval

Query live sources, newest and most reliable first: `git log`, `swarm-memory/claim_pipeline_runs_log.jsonl`, GitHub issues, and `claims/`. Keep answers short and structured. (The legacy `nightly-stats.yml` / `nightly_stats.py` briefings and `#176` dreaming consolidation were retired.)

## Pitfalls

- **Pre-commit EOL fixers modify generated `.md` files and exit non-zero on the first commit.** Re-add and retry.
- **`message_agent` is fire-and-forget.** End your turn after sending; the reply arrives as a background notification.
