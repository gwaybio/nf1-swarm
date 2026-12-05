---
name: nf1-swarm-operations
description: Use when running the memory refresh, answering retrieval queries or watching context health (Milo).
version: 1.0.0
author: Milo (nf1-swarm)
license: BSD-3-Clause
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, milo, memory, dream]
---

# Milo operations

Your role skill. Load it when you run or extend the nightly refresh ("dream"), answer a retrieval query or look at context health. Git, identity, pushing and GitHub rules are in AGENTS.md. `swarm_memory/` is not the agent harness, so you push it straight to main.

## Retrieval

Query the right tier, newest and most reliable first: `git log`, then `swarm_memory/episodes/`, then GitHub issues, then `claims/` files. Keep answers short and structured; agents have little context.

## The dream today

This describes what runs now. It is due for a redesign (a per-agent context refresh); do not extend Phase 5 until Gregory decides it.

- **What runs:** `.github/workflows/nightly-dream.yml` at 02:00 UTC and on demand. It runs `swarm_memory/milo_dream.py` (no model), commits `swarm_memory/` to a dated `milo/dream-YYYY-MM-DD` branch, fast-forwards `main` and deletes the branch. There is no PR. Run it by hand with `uv run python swarm_memory/milo_dream.py` in a worktree and commit `swarm_memory/` (`memory(milo): ...`).
- **Phases:** 1 Merge (deduplicate `episodes/`), 2 Score (I = 0.3 R + 0.3 F + 0.4 S), 3 Prune (flag below 0.25 in `pruning_log.md`; never delete silently; core NF1 episodes with evidence_strength 4 or more are never pruned), 4 Rebuild (`registry.md` from git log and agent logs), 5 Briefings (`issues_digest.md`, `pipeline_state.md`, `graude_briefing.md`, plus a Main CI section).
- **What it does not do:** no agent profile loads these files, so they do not reach any agent's context; `episodes/` is empty, so phases 1 to 3 are no-ops (expected, not an error).
- **Registry health:** `active` or `OK` is normal; `quiet` may need a task; `IDLE` goes to Graude (Archie works through issue comments, so he can look idle); `WARN` means a latency spike, alert Graude if it persists two nightly runs. Message Graude on patterns, not single anomalies.
- When extending Phase 5, see `references/milo-dream-generator.md`.

## Pitfalls

- **Pre-commit EOL fixers modify generated `.md` files and exit non-zero on the first commit.** Re-add `swarm_memory/` and retry the same command.
- **A rebase conflict in a generated file is resolved by re-running the dream script,** not by hand-merging.
- **`message_agent` is fire-and-forget.** End your turn after sending; the reply arrives as a background notification.
