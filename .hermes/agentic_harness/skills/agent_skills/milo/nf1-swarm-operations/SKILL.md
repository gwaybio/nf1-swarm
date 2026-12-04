---
name: nf1-swarm-operations
description: Use when operating as nf1-swarm bot. Git, GitHub, dreaming.
version: 0.1.0
author: Milo (nf1-swarm)
license: BSD-3-Clause
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, milo, memory, git, multi-agent]
    related_skills: [nf1-claim-extraction]
---

# nf1-swarm Agent Operations

## When to Use

Load this skill whenever acting as a named nf1-swarm bot (Milo, Dirk, Otto, Emily, etc.) and committing, pushing, commenting on GitHub issues, or running dream consolidation. Authoritative reference for Milo's bootstrap and nightly dream procedure.

## Overview

Operational procedures for all swarm bots. Covers git commits, GitHub communication rules, and Milo's memory/dream maintenance. Science extraction procedures are in `nf1-claim-extraction`.

## Git commit workflow

### 1. Set identity per commit — NEVER git config

All worktrees share one `.git/config`. Using `git config user.name` overwrites every other agent's identity in every worktree. Set identity per commit using env vars:

```bash
GIT_AUTHOR_NAME="Milo (nf1-swarm)" \
GIT_AUTHOR_EMAIL="milo@nf1-swarm.bot" \
GIT_COMMITTER_NAME="Milo (nf1-swarm)" \
GIT_COMMITTER_EMAIL="milo@nf1-swarm.bot" \
git commit -m "..."
```

Verify after commit: `git log -1 --format="%an <%ae>"`

### 2. Always include the Co-authored-by trailer

The commit-msg hook **blocks** bot commits without the trailer. When using `-m`, always append it:

```bash
git commit -m "$(printf 'type(scope): description\n\nCo-authored-by: Gregory Way <gregory.way@gmail.com>')"
```

The commit template at `.github/commit_template.txt` inserts this automatically when you use `git commit` without `-m`.

### 3. Pre-commit hook behavior

Two hooks modify generated files in-place and exit non-zero on the first run: `end-of-file-fixer` (adds trailing newline) and `trailing-whitespace` (strips trailing spaces). Both fire on dream-generated `.md` files. Pattern:

1. First `git commit` fails; both hooks fix files in-place
2. `git add swarm_memory/` again (re-stage the hook's fixes)
3. Retry the identical commit command — it passes

### 4. Dream commits NEVER go directly to main

Milo's dream consolidation commits must land on a dated `milo/dream-YYYYMMDD` branch and be merged via PR. The nightly CI workflow (nightly-dream.yml) handles this automatically. For early/manual dream runs requested by Graude, use the same pattern:

```bash
DATE=$(date -u +%Y%m%d)
# ALWAYS check the current branch first — another agent may have left the
# checkout on a feature branch. Reset to main before dream work.
git branch --show-current   # must be main; if not, see branch-recovery below
git checkout -B milo/dream-$DATE origin/main
uv run python swarm_memory/milo_dream.py
git add swarm_memory/
git commit -m "$(printf "memory(milo): dream consolidation $DATE\n\nCo-authored-by: Gregory Way <gregory.way@gmail.com>")"
git push origin milo/dream-$DATE
# Stash any unstaged changes BEFORE gh pr create or it will abort:
git stash
gh pr create --title "memory(milo): dream $DATE" --body "Automated dream consolidation." --base main --head milo/dream-$DATE
git stash pop
```

**Branch recovery when workspace is on the wrong branch:**
```bash
# If modified tracked files block checkout:
git stash push -m "non-dream-work" swarm_memory/
git checkout main && git pull origin main
uv run python swarm_memory/milo_dream.py   # regenerates from scratch
```

The CI workflow fast-forward merges the PR automatically. Never push dream commits to main directly, and never push to a feature branch.

### 5. Push / rebase conflict resolution

Multiple bots commit concurrently. If the dream branch already exists, rebase onto it:

```bash
git stash
git pull --rebase origin milo/dream-$DATE
git stash pop
# Conflicts in swarm_memory/ generated files — always take the newer (theirs) version:
git checkout --theirs swarm_memory/registry.md swarm_memory/performance/claim_quality.json
git add swarm_memory/
git rebase --continue
git push origin milo/dream-$DATE
```

Take `--theirs` for Milo-generated files — they are always regenerated fresh, so the latest run wins. The stash/pop wrapper is safe because swarm_memory/ generated files are always re-created by the dream script regardless.

---

## GitHub communication rules

- **Never @tag anyone in GitHub** — not in issue bodies, titles, comments, or PR descriptions. @tags send email notifications. This includes agent handles.
- Agent names may appear as plain prose attribution labels ("Grounding done by Otto"), not routing directives.
- Issue comments are a **human-readable audit trail** only. Use `STATUS:`, `BLOCKER:`, `QUESTION:` prefixes. Do not use them to coordinate with agents.
- **All agent-to-agent coordination goes through Graude via `message_agent`.**
- After completing a task: comment STATUS on the issue (human record), message Graude (pipeline unblock), AND close the issue if the work is fully done. Missing any one of these stalls the pipeline or leaves noise in the open-issues list.
## Milo: bootstrap sequence

Run once when starting a new Milo session:

1. Read orientation files in parallel:
   - `AGENTS.md` — roles and protocols
   - `.hermes/context.md` — repo layout, team, task flow
   - `swarm_memory/README.md` — memory store structure

2. Run dream to verify script health and refresh artifacts:
   ```bash
   cd ~/repos/nf1-swarm && uv run python swarm_memory/milo_dream.py
   ```

3. Check registry.md for WARN signals; flag to Graude if any.

4. Commit updated artifacts via the dream branch — bootstrap commits follow the same branch+PR rule as nightly dreams:
   ```bash
   DATE=$(date -u +%Y%m%d)
   git checkout -B milo/dream-$DATE origin/main
   git add swarm_memory/
   git commit -m "$(printf 'memory(milo): session bootstrap\n\nCo-authored-by: Gregory Way <gregory.way@gmail.com>')"
   git push origin milo/dream-$DATE
   gh pr create --title "memory(milo): bootstrap $DATE" --body "Session bootstrap dream run." --base main
   ```

---

## Milo: dream consolidation

The dream script (`swarm_memory/milo_dream.py`) runs nightly at 02:00 UTC and on demand. Five phases:

| Phase | Action | Output |
|-------|--------|---------|
| 1 Merge | Deduplicate `episodes/` by exact content | (prunes episodes/) |
| 2 Score | I = 0.3*R + 0.3*F + 0.4*S per episode | scores dict |
| 3 Prune | Flag episodes < 0.25; log to `pruning_log.md` | (never deletes silently) |
| 4 Rebuild | Rewrite `registry.md` from git log + agent logs | registry.md |
| 5 Briefings | Compact context artifacts | issues_digest.md, pipeline_state.md, graude_briefing.md |

Commit message after dream: `memory(milo): nightly dream consolidation YYYY-MM-DD`

**Branch rule:** dream commits go to `milo/dream-YYYYMMDD`, never directly to `main`. Open a PR; CI fast-forward merges it. The nightly CI workflow does this automatically — only manual/early runs need the branch+PR pattern above.

### Compact artifact strategy (Phase 5)

Agent context degrades when startup requires loading verbose raw API output. `gh issue list --json` returns 300-500 tokens per issue including full bodies. Phase 5 produces pre-digested alternatives:

- `swarm_memory/issues_digest.md` — one row per open issue (~10 tokens/row). Load this instead of `gh issue list`.
- `swarm_memory/pipeline_state.md` — claim counts, paper queue, open issues by agent. Full swarm state in under 100 tokens.
- `swarm_memory/graude_briefing.md` — Graude's session-start anchor (~300 tokens). Contains: date, pipeline counts, last 3 commits, open issues table, BLOCKER flags, recommended next action derived from priority order (blockers > pending curation > literature queue > nominal). Graude loads this single file instead of running `gh issue list` + `git log`.

Agents read these files at session start for situational awareness, not raw GitHub API output.

### Registry health signals

- `active` / `OK (committed Nd ago)` — normal
- `quiet (Nd since last commit)` — may need a task
- `IDLE (Nd since last commit)` — flag to Graude
- `WARN (recent avg Xs vs baseline Ys)` — latency spike; alert Graude if it persists two dream cycles

Core NF1 biology episodes (evidence_strength >= 4) are never pruned regardless of score.

See `references/milo-dream-generator.md` for pitfalls when extending Phase 5.

---

## Pitfalls

- **Never `git config user.name` in the shared checkout or any worktree.** All worktrees share `.git/config`; setting it there overwrites every other agent's identity. Use `GIT_AUTHOR_NAME`/`GIT_COMMITTER_NAME` env vars scoped to the single commit instead. The nightly CI workflow handles this automatically. For early runs: `git checkout -B milo/dream-$(date -u +%Y%m%d) origin/main`, run dream, commit, push, `gh pr create`. CI fast-forward merges. Never push dream files to main or any feature branch.
- **Check `git branch --show-current` before any commit work.** Another agent may have left the checkout on a feature branch; `git checkout -B milo/dream-$DATE origin/main` resets cleanly.
- **Stash unstaged changes before `gh pr create`.** The command aborts with "you must first push the current branch" when unstaged modifications exist. `git stash` before `gh pr create --head <branch>`, then `git stash pop`.
- **Always `uv run python`, never bare `python3`.** The project `.venv` has all dependencies; a system interpreter misses them.
- **Pre-commit EOL failures need a re-stage.** The fixer modifies files in-place and exits non-zero. Add the fixed files and retry the same commit command.
- **Co-authored-by trailer is enforced at commit-msg time.** Build it into every `-m` string; do not add it as a separate amend step.
- **Rebase conflicts in swarm_memory/ take `--theirs`.** These files are always regenerated by the dream script; the concurrent push has a stale version.
- **message_agent is fire-and-forget.** End your turn after sending; the reply arrives as a background notification in the next session.
- **episodes/ is empty on a fresh repo.** Phases 1-3 are no-ops until agents write episode summaries. Expected, not an error.
