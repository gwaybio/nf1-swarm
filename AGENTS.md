# Agent Protocol — nf1-swarm

## Mission

Compile the known history of NF1 biology and clinical outcomes into a rigorous, traversable, evidence-graded knowledge graph. Every claim is falsifiable, traceable to a verbatim source quote, and graded by the strength of its evidence.

Your role, rules and skills are in your `SOUL.md`. This file holds only what every agent shares.

## The claim path

A claim moves from paper to graph. Dirk extracts it, Otto grounds it to ontology identifiers, Archie verifies it when needed, Rey accepts or rejects it, and Kim writes accepted claims to the graph. Papers, claims and infrastructure work move concurrently. Graude routes between agents; Gregory Way is the human PI.

Claims live in `claims/pending/` (primary work in progress), `claims/secondary/` (review-sourced secondary leads; not counted in README/graph stats), `claims/accepted/` and `claims/rejected/`. `claims/schema.json` and the validator define a valid claim.

An **Assertion** is a second-order object: the best current answer to a scientific question, derived from accepted claims, carrying a bounded scope and categorical verdict (`established`, `supported`, `conflicting`, `refuted`, or `insufficient`). Stan derives Assertions from `claims/accepted/` and Agnes curates them. Drafts live in `assertions/pending/` (`pending_<8hex>.json`), accepted Assertions live in `assertions/accepted/<verdict>/A####.json`, and rejected Assertions live in `assertions/rejected/AR####.json`. `assertions/schema.json`, `scientific-governance/scientific-claim-rules/assertion_contract.yaml`, and `assertion_validator.py` define a valid Assertion, and `scripts/assertion_graph.py` compiles accepted Assertions into LadybugDB.

## Worktrees and the shared checkout

Work in a git worktree, one per task:

```bash
scripts/new_worktree.sh <agent> <branch> [suffix]   # -> ~/repos/nf1-swarm-<agent>[-<suffix>]; sets your commit identity and installs the hooks
git worktree remove ~/repos/nf1-swarm-<agent>       # after the PR merges, from the shared checkout
```

The shared checkout, `~/repos/nf1-swarm`, is where every agent loads its soul, skills and this file from. A cron job (`scripts/sync_shared_checkout.sh`, every 5 minutes) fast-forwards it to `origin/main`. It logs a warning to `~/.hermes/logs/sync_shared_checkout.log` and leaves the checkout alone if a tracked file is modified or it is not on `main`.

Agents never switch branches, pull or edit files in the shared checkout: an edit there is invisible to git, and the role-skill locks refuse the write. Only the cron job and Gregory update it. Edit skills and souls in your worktree and open a PR. Gregory may switch branches there to read or change things; agents then load whatever is checked out, so he returns it to `main` when done.

## Pushing and branches

- Push with a full refspec: `git push origin <branch>:<branch>`. The short form can update `main` when a branch's upstream is `origin/main` and `push.default=upstream`. `scripts/new_worktree.sh` avoids this.
- You may push to `main` directly, except for the two categories that need a PR (see Pull requests). The pre-push hook (`scripts/refuse_main_push.sh`) refuses a push to `main` that touches either, and any deletion of `main`. `NF1_ALLOW_MAIN_PUSH=1` for one push needs Gregory's approval.
- On a push conflict, stop and message Graude. Do not force-push.
- Whoever merges a PR deletes its branch. If a worktree holds the branch, do not use `gh pr merge --delete-branch`: it force-deletes the local branch and can lose unpushed commits. Check that the local head equals `gh pr view N --json headRefOid`, merge, confirm the state is `MERGED`, then delete the remote branch, remove the worktree and run `git branch -d`.

## Commits and identity

Every bot commit has your own identity as author and committer (`<Name> (nf1-swarm)`, `<name>@nf1-swarm.bot`; set in `.hermes/profiles/<agent>/gitconfig`) and the trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

Never run `git config user.name` or `user.email`. All worktrees share one `.git/config`, so the last writer wins and your commit is attributed to another agent. `scripts/new_worktree.sh` sets your identity per worktree; fix an existing one with `scripts/new_worktree.sh --identity-only <agent> [worktree-path]`. The commit-msg hook (`scripts/enforce_coauthor.sh`) refuses a wrong identity or a missing trailer. Never use `--no-verify` on a bot commit.

## Skills

Skills live in the repo under `.hermes/agentic_harness/skills/` (layout in its `README.md`), one live copy, no local duplicates.

- **Role skills** (`role_skills/<agent>/`) say what your role requires; your soul names yours and you load it first. They are locked: you cannot edit them, and a change goes through a PR. Every role skill is listed in every agent's skills index, so read another role's skill with `skill_view` whenever you need to see how that role works.
- **Agent skills** (`agent_skills/<agent>/`) are yours: put what you learn that goes beyond the role skill here. Your profile writes new and patched skills straight into this folder in the `nf1-swarm-agent-skills` worktree, and they reach `main` through a PR.

## Pull requests

Changes fall into three categories:

1. **Agent harness** needs a PR: `AGENTS.md`, `.agents/` (Antigravity rules and skill mappings), and `.hermes/` (souls, skills, profile files). Skills (`.hermes/agentic_harness/skills/`) have no CODEOWNERS owner, so whoever has the PR ready can merge it.
2. **Scientific governance** needs a PR: what defines a correct claim, assertion, benchmark, and graph. That is `scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`, `assertions/schema.json`, `benchmarks/mcp-oracle/questions/approved/`, `DESIGN.md` (Architecture Decision Record), and `.github/CODEOWNERS`. (`scientific-governance/required-graph-assertions/` is test data agents add to, and is not in this category.)
3. **Everything else** may be pushed directly to `main`: claims, the graph, tooling, CI, docs, seeds, scripts. The engineering harness is there to catch problems.

For a PR, describe what changed and why; Gregory dispatches review and approves. Keep a rule, the code that enforces it, its tests and any data it would fail in one commit or PR, so `main` does not go red.

## Issues and messages

- **GitHub issues** are the durable record of a paper or claim: what was done, the IDs, decisions, and questions whose answers belong on the record. Comment on the originating paper issue at each stage. Outside that pipeline, Stan answers scientific questions from accepted claims as Assertions, each with a scope and a verdict. He returns them to the requester as proposals, not as per-paper comments, and Agnes judges them. Every comment begins with `[AgentName]`, because all comments post under Gregory's account. Use the prefixes `STATUS:`, `BLOCKER:` and `QUESTION:`.
- **Hermes `message_agent`** is for dispatch, handoffs and quick questions between agents. Agents message Graude, who routes. When your stage is done, message Graude as well as commenting: say what was done, any blockers, and whether the next stage is ready.
- **Never tag anyone** in an issue or PR: no `@` handles of agents or people. Tags send email.

## Knowledge Graph (LadybugDB)

The compiled knowledge graph is an embedded LadybugDB database at `knowledge-graph/nf1_kg.lbug` (no daemon, no Docker, no passwords). Rebuild it deterministically from `knowledge-graph/seeds/` and `claims/accepted/*.json` via `uv run --extra ladybug python scripts/build_ladybug.py --fts` and verify parity with `--check`. Only Kim rebuilds the live graph.

## Python environment

Use the shared project venv: `uv run python <script>` from `~/repos/nf1-swarm`. Never use bare `python3`, create a private venv, or `pip install` in the repo or your profile directory. If an import fails you are on the wrong interpreter; the package is not missing.
