---
name: git-commit-and-ci-editing
description: Use when committing fixes or editing CI YAML scripts.
version: 1.0.0
author: emily
license: MIT
metadata:
  hermes:
    tags: [git, github, ci, yaml, commit]
    related_skills: []
---

# Git Commit and CI Editing

## When to Use
- Committing changes in a git repo where pre-commit hooks or other in-flight work may already have content staged.
- Editing a CI workflow YAML file (GitHub Actions, GitLab CI, etc.) whose `run:` steps embed a quoted script (python -c, inline heredocs).
- Closing out GitHub issues/PRs from the CLI and confirming CI status before declaring a fix done.

## After every completed task — message Graude

After commenting on the GitHub issue, always send a Hermes message to Graude:
```
message_agent(target='graude', message='<brief summary: what done, any flags, next stage ready?>')
```
The GitHub comment is for humans. The Hermes message causes Graude to route to the next stage. Without it the pipeline stalls.

## Required commit trailer

Every bot commit **must** include this trailer or the `commit-msg` hook blocks it:
```
Co-authored-by: Gregory Way <gregory.way@gmail.com>
```
When using `git commit -m`, always append it:
```bash
git commit -m "fix(area): description

Co-authored-by: Gregory Way <gregory.way@gmail.com>"
```
The hook is at `scripts/enforce_coauthor.sh` (installed at `.git/hooks/commit-msg` via `uv run pre-commit install`). Gregory's own commits (`gregory.way@gmail.com`) are exempt. All bot identities (`*.nf1-swarm.bot`) are not.

The commit-msg hook also runs on merge commits — always merge with the trailer:
```bash
git merge origin/main -m $'Merge origin/main\n\nCo-authored-by: Gregory Way <gregory.way@gmail.com>'
```
Never `--no-verify`.

## Commit identity — never `git config user.name`

All worktrees share one `.git/config`, so `git config user.name/email` is last-writer-wins: another agent's value silently replaces yours.

- Create worktrees with `scripts/new_worktree.sh <agent> <branch> [suffix]` (once merged to main). It sets identity with `git config --worktree` (`extensions.worktreeConfig`) and installs the commit-msg hook. `--identity-only <agent>` repairs an existing worktree.
- Until it exists on main, or for a single command, set `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` in the environment (`Emily (nf1-swarm)` / `emily@nf1-swarm.bot`).
- Always check `git log -1 --format='%an <%ae>'` before pushing.
- The commit-msg hook reads identity with `git var GIT_AUTHOR_IDENT`, not `git config user.email` (the latter ignores env vars). A hook that must stop mis-attribution should also tie the COMMITTER to the running agent and exempt only commits where no agent profile is present.
- Keep validation patterns in the hook and in the creating script identical (e.g. the agent-name character set); a name the script accepts but the hook rejects locks the agent out.
- A setup script must copy the hook from beside itself (`$(dirname "${BASH_SOURCE[0]}")`), not from the target worktree or `--base` revision; and `unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR` first since `git -C` does not override inherited `GIT_DIR`.
- Install hooks into `$(git rev-parse --git-common-dir)/hooks` (shared by every worktree); a bare `.git/hooks` path fails in a linked worktree where `.git` is a file.
- A refused commit must print what git would have used and the one command that fixes it.
- Push with explicit refspec `git push origin <branch>:<branch>`; also set `push.default=current` in the shared config and install a pre-push hook that refuses `refs/heads/main` unless a documented env var is `1`. Hook installer design and path-scoped main-push policy: see `references/hook-installers-and-push-guards.md`.
- `gh pr merge --delete-branch` removes a worktree and force-deletes the local branch: compare `git rev-parse <branch>` with `headRefOid` first, confirm `state` is `MERGED`, then `git branch -D`. See `references/git-advanced-workflows.md` for squash-merge cleanup and stacked-PR patterns.

## Emily's scope — do not overstep

Emily fixes **infrastructure**: CI, tooling, schema mechanics, Python harness code.

**Default rule:** do not touch claim JSON files. Flag broken claims to Graude via `message_agent` and stop.

**Exception — Graude-directed mechanical fixes** when the correct value is unambiguously determinable from existing claim content without reading the source paper:
- Setting `rejection_class` based on existing `rejection_reason` text is a mechanical read.
- Changing `evidence_type` to match the rubric when the claim text alone confirms the assay type is acceptable.
- Changing `evidence_strength` or `claim_text` requires reading the source paper — NOT Emily's call.

Never: change `status`, move claims between directories, or write `rejection_reason` content without an explicit Graude directive.

Agent secrets (e.g. a database password) reach tools only through the profile's `.env` (`$HERMES_HOME/.env`), not `~/.bashrc`; check by variable NAME only (`printenv NAME`), never print values. Scripts should use `os.environ.get(NAME, documented_default)`, not `os.environ[NAME]`.

## Use a private git worktree — the shared checkout is switched by other agents

Before touching a branch, run `git branch --show-current`. Better: work in your own worktree so nobody can move your HEAD:
```bash
git worktree add ~/repos/<repo>-emily <branch>   # then set identity per above
```
In a worktree `.git` is a file, so a hook install that does `cp ... .git/hooks/commit-msg` fails. Hooks live in `$(git rev-parse --git-common-dir)/hooks`. While the repo's pre-commit entry still uses `.git/hooks`, commit with `SKIP=install-commit-msg-hook git commit ...` (the Co-authored-by trailer is still required). Create from a clean `git fetch`; `uv sync`/`.venv` is per-worktree. Remove when the branch merges (`git worktree remove`).

## Atomic checkout + edit + commit via execute_code

When branch fidelity is critical (you must commit on a specific branch, not main), do checkout / file edit / `git add` / `git commit` atomically in a single `execute_code` call using `subprocess`:

```python
import subprocess, os
REPO = "/path/to/repo"
def run(cmd):
    r = subprocess.run(cmd, cwd=REPO, text=True, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd}\n{r.stderr}")
    return r.stdout.strip()
run(["git", "stash"])
run(["git", "checkout", "feat/my-branch"])
branch = run(["git", "branch", "--show-current"])
assert branch == "feat/my-branch", f"Wrong branch: {branch}"
# --- make file edits here (open/write directly, not via patch tool) ---
content = open(f"{REPO}/path/to/file.py").read().replace("old", "new")
open(f"{REPO}/path/to/file.py", "w").write(content)
# ---
run(["git", "add", "path/to/file.py"])
run(["git", "commit", "-m", "fix: description\n\nCo-authored-by: Gregory Way <gregory.way@gmail.com>"])
```

## Rebasing a branch onto updated main

```bash
git stash
git rebase origin/main
git stash pop
# After rebasing a branch that was already pushed:
git push origin <branch> --force-with-lease
```
If skipped commits appear ("skipped previously applied commit"), verify with `git log --oneline -5` that your intended commit is at HEAD.

**uv.lock conflicts:** never hand-merge; take incoming and regenerate:
```bash
git checkout --theirs uv.lock && git add uv.lock
# after the rebase completes:
uv lock && git add uv.lock
```

**Branch contaminated by another agent's commits, auditing shared-checkout work, post-history-rewrite rebasing, seed/migration Cypher patterns, stacked PRs:** see `references/git-advanced-workflows.md`.

## Before every commit

- Run `git status --short` and `git diff --staged --stat` immediately before `git commit`, even when you only ran `git add <specific files>`. Pre-commit hooks or earlier sessions can leave unrelated content already staged; `git commit` commits the whole index.
- If unexpected content is staged, `git reset <file>` it back out and commit it separately — one commit, one concern.
- If a pre-commit hook stashes unstaged changes mid-commit (visible as "Stashing unstaged files" / "Restored changes"), re-run `git status --short` after the commit; hooks like end-of-file-fixer can leave further files modified that need their own follow-up commit.

## Editing CI YAML with embedded nested-quoted scripts

- Do not hand-write escape sequences for `python -c "..."` (or any script with its own quoting) inside YAML. Layered bash+python+YAML quoting compounds fast. Measure the exact backslash count on an adjacent *working* line programmatically and reapply that exact count.
- `yaml.safe_load()` only proves the YAML parses — it does not catch quoting bugs inside an embedded script string. After editing, extract the specific step's `run:` field via `yaml.safe_load(open(path))['jobs'][<job>]['steps']` and execute that exact extracted string locally against a real instance of the service. Run it twice if the step is meant to be idempotent.

## Terminal secret redaction breaks string-matching edits

If a file contains a credential-like substring (e.g. `--password foo`, a token, a key), the terminal tool silently redacts it in command output. Any edit approach that relies on matching the *displayed* string will silently fail. Workaround: pipe through `base64 -w0 file > tmp.b64`, decode in a script to recover the real bytes, and anchor on structure/markers (a step name, a surrounding line) rather than on the redacted span. Never print the recovered secret value directly.

## Renaming directories across a whole repo

See `references/git-advanced-workflows.md` for the full 7-point checklist: `git mv` nesting trap, Python `Path()` token-split constants, pre-commit config updates, never `git add -A` a rename, mechanical completeness verification, rebase conflict resolution, and rebasing a substitution-only commit.

## Debugging CI scripts that silently die early

In bash under `set -e`, `((x++))` returns exit status 1 when `x` is 0 (the arithmetic result is zero, which bash treats as false). Symptom: a test harness prints "PASSED" for step 1 and exits with code 1, as if step 2 never ran. Fix when you own the script: use `x=$((x + 1))` or `((x++)) || true`. When the script is CODEOWNERS-protected, invoke the underlying Python scripts directly and treat those exits as ground truth. Reproduce the bug in a 6-line scratch script before applying and re-running the real harness.

## Verify the call path, not just the dependency

When a CI fix installs or enables a plugin (e.g. `NEO4J_PLUGINS='["apoc"]'`), check whether any existing CI step actually *calls* the plugin's code path. If nothing does, add an explicit verification step that calls the specific function and asserts its output. Reset any shared state the verification step creates so downstream steps start clean.

## GitHub issue/PR etiquette — no @ tagging

**Never use `@handle` syntax** in issue comments, PR bodies, or PR descriptions. It fires GitHub notifications to real users. Reference people by name only: "Gregory", "Rey", "Graude", "Otto". This applies to every field: title, body, comment, review.

## Working on a branch another agent's worktree already holds

Never touch that agent's files or threads. Before every push: `git fetch`, merge `origin/<branch>` (fast-forward when possible; never rebase or force-push), push with `git push origin HEAD:<branch>`, one push per review round. Re-run the full test set on the new head and rewrite the PR body so it describes the final diff, attributing others' commits to them.

## GitHub Actions patterns

Per-job concurrency groups, Docker image caching, permissions for push jobs, webhook notifications, dependabot PR review, retroactive comment editing, pagination patterns, issue-form parsing: see `references/github-actions-patterns.md`.

## Python patterns

See `references/python-patterns.md` — stdlib parsing (dates, identifiers), idutils/biopython, csv.writer lineterminator, fcntl.flock rebuild lock, atomic file publish, TYPE_CHECKING guard, SQLite nullable UNIQUE, stdout/stderr separation, cron stats updates, and bmt/Biolink spec gating.
