# Agent Protocol — nf1-swarm

## Mission

Compile the known history of NF1 biology and clinical outcomes into a rigorous, traversable, evidence-graded knowledge graph. Every claim is falsifiable, traceable to a verbatim source quote, and graded by the strength of its evidence.

Your role, rules and skills are in your `SOUL.md`. This file holds only what every agent shares.

## The claim path

A claim moves from paper to graph. Dirk extracts it, Otto grounds it to ontology identifiers, Archie verifies it when needed, Rey accepts or rejects it, Kim writes it to the graph, and Stan scores confidence as evidence accumulates. Papers, claims and infrastructure work move concurrently. Graude routes between agents; Gregory Way is the human PI.

Claims live in `claims/pending/`, `claims/accepted/` and `claims/rejected/`. `claims/schema.json` and the validator define a valid claim.

## Worktrees and the shared checkout

Work in a git worktree, one per task:

```bash
scripts/new_worktree.sh <agent> <branch> [suffix]   # -> ~/repos/nf1-swarm-<agent>[-<suffix>]; sets your commit identity and installs the hooks
git worktree remove ~/repos/nf1-swarm-<agent>       # after the PR merges, from the shared checkout
```

The shared checkout, `~/repos/nf1-swarm`, is where every agent loads its soul, skills and this file from. A cron job (`scripts/sync_shared_checkout.sh`, every 5 minutes) fast-forwards it to `origin/main`. It logs a warning to `~/.hermes/logs/sync_shared_checkout.log` and leaves the checkout alone if a tracked file is modified or it is not on `main`.

Agents never switch branches or edit files in the shared checkout: an edit there is invisible to git. Edit skills and souls in your worktree and open a PR. Gregory may switch branches there to read or change things; agents then load whatever is checked out, so he returns it to `main` when done.

## Pushing and branches

- Push with a full refspec: `git push origin <branch>:<branch>`. The short form can update `main` when a branch's upstream is `origin/main` and `push.default=upstream`. `scripts/new_worktree.sh` avoids this.
- The pre-push hook (`scripts/refuse_main_push.sh`) refuses a push to `main`. `NF1_ALLOW_MAIN_PUSH=1` for one push needs Gregory's approval. This rule is being revisited.
- On a push conflict, stop and message Graude. Do not force-push.
- Whoever merges a PR deletes its branch. If a worktree holds the branch, do not use `gh pr merge --delete-branch`: it force-deletes the local branch and can lose unpushed commits. Check that the local head equals `gh pr view N --json headRefOid`, merge, confirm the state is `MERGED`, then delete the remote branch, remove the worktree and run `git branch -d`.

## Commits and identity

Every bot commit has your own identity as author and committer (`<Name> (nf1-swarm)`, `<name>@nf1-swarm.bot`; the full list is in `.github/bot_identities.md`) and the trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

Never run `git config user.name` or `user.email`. All worktrees share one `.git/config`, so the last writer wins and your commit is attributed to another agent. `scripts/new_worktree.sh` sets your identity per worktree; fix an existing one with `scripts/new_worktree.sh --identity-only <agent> [worktree-path]`. The commit-msg hook (`scripts/enforce_coauthor.sh`) refuses a wrong identity or a missing trailer. Never use `--no-verify` on a bot commit.

## Pull requests

Open the PR with a description of what changed and why. Gregory dispatches review and decides.

Protected paths, which only Gregory approves and merges by PR: `scientific-governance/claim-validation-harness/`, `scientific-governance/scientific-claim-rules/`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`, `.github/CODEOWNERS`, `AGENTS.md`, `DESIGN.md`, `METHODS.md` and `.hermes/` (except `.hermes/skills/`, which has no owner).

One PR holds a rule, the validator code that enforces it, its tests, and any data it would fail. A claim change that needs a graph migration carries the migration. Avoid stacking PRs on each other's branches.

## Issues and messages

- **GitHub issues** are the durable record of a paper or claim: what was done, the IDs, decisions, and questions whose answers belong on the record. Comment on the originating paper issue at each stage. Every comment begins with `[AgentName]`, because all comments post under Gregory's account. Use the prefixes `STATUS:`, `BLOCKER:` and `QUESTION:`.
- **Hermes `message_agent`** is for dispatch, handoffs and quick questions between agents. Agents message Graude, who routes. When your stage is done, message Graude as well as commenting: say what was done, any blockers, and whether the next stage is ready.
- **Never tag anyone** in an issue or PR: no `@` handles of agents or people. Tags send email.

## Neo4j

URI `bolt://localhost:7687`, user `neo4j`. The password comes only from the `NEO4J_PASSWORD` environment variable (a GitHub secret of the same name in CI). Never hardcode it and never fall back to a default. If auth fails, stop and message Graude: repeated failures lock out every agent.

## Python environment

Use the shared project venv: `uv run python <script>` from `~/repos/nf1-swarm`. Never use bare `python3`, create a private venv, or `pip install` in the repo or your profile directory. If an import fails you are on the wrong interpreter; the package is not missing.
