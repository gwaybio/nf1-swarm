---
name: nf1-graph-migrations
description: Use when building or checking the Neo4j graph from claims.
---

# Building the graph (nf1-swarm, repo ~/repos/nf1-swarm)

The graph is a derived view (DESIGN.md G1, G9). `scripts/build_graph.py` rebuilds it in full from the seeds (`knowledge_graph/seeds/0*.cypher`) and `claims/accepted/*.json`, deterministically, in one transaction. There is no incremental writer, no per-claim write, no `unique_on` key and no new migration: migrations 001 to 013 are the frozen record of how the graph was built before. Only accepted claims enter the graph (G5a); a rejected claim stays in `claims/rejected/`. Entity nodes are keyed on the CURIE in `id` (G3a). To change the graph, change the seeds or the claim files and rebuild; never write to the graph by hand.

## Per-task setup
- Work as AGENTS.md says (worktree, identity, explicit refspec, `[Kim]` comments). Neo4j: `NEO4J_URI` and `NEO4J_PASSWORD` from the environment, no default for either; do not guess the password after an auth failure.
- **Never push to another agent's branch**, even when asked to address review comments on it. A branch cut from a remote ref inherits it as upstream, so run `git branch --unset-upstream` right after `git worktree add`, push `refs/heads/<mine>:refs/heads/<mine>`, and check `git ls-remote origin <mine>`. For a change to someone else's PR, open your own branch stacked on theirs and tell Graude.
- If Graude's task arrived as a message to you, put the reply in your final answer instead of calling `message_agent`.

## Running the builder
The script's docstring is the reference; read it first. Flags:
- No flag: a dry run. It builds, checks and rolls back, then prints the report.
- `--apply`: commit, only when every check passes. `--schema` with `--apply` runs `knowledge_graph/schema/*.cypher` first. On a live apply (`bolt://localhost:7687` with `NF1_BUILD_LIVE=1`), `scripts/close_graphed_issues.py` runs automatically right after commit to close open `[DIRK]` issues whose PMIDs were built and have 0 claims in `claims/pending/` (pass `--no-close-issues` to skip).
- `--check`: exit 1 if the running graph differs from a fresh build (drift between the claim files and the graph).
- `--schema-only`: run the schema files alone and list what was dropped, created and kept.
- `NEO4J_URI` is explicit every time (the live graph is `bolt://localhost:7687`). `--apply` and `--schema-only` on port 7687 also need `NF1_BUILD_LIVE=1`; rehearse on a scratch instance first. How the scratch instance is started: unknown.
- Order: dry run, read the report, then `--apply`. Before applying to the live graph, send the dry-run report to Graude (Graude's rule is to ask Gregory first), then run `--check` after applying to confirm.

## Complementary LadybugDB build
`scripts/build_ladybug.py` builds the same derived graph (from `load_inputs()` / `make_plan()` in `scripts/build_graph.py`, Option A: per-label node tables + `REL TABLE GROUP`s) into a single embedded `.lbug` file (gitignored, default path in the script's docstring) without touching Neo4j or GitHub issues:
- `uv run --extra ladybug python scripts/build_ladybug.py [--fts]` — atomic temp build, runs all 14 verification checks, and swaps into `--output` (add `--fts` for a full-text index on `Claim.claim_text`).
- `uv run --extra ladybug python scripts/build_ladybug.py --check` — exit 1 if the existing `.lbug` file differs from a fresh build.
- Because the LadybugDB build is local and never touches live Neo4j, it does not require `NEO4J_URI`, `NEO4J_PASSWORD`, or `NF1_BUILD_LIVE=1`.
- Kim also co-governs read-only MCP oracle query and schema parity across Neo4j and LadybugDB (`scripts/mcp_oracle.py`) alongside Emily whenever node labels, edge types, or Cypher patterns change.

## Reading the report
Look at the failed checks first, then at the nodes built with an `id` only (no name): their names come from the seed node, else `knowledge_graph/seeds/entity_names.csv`. Report them to Graude. Counts by label and type are the before/after you compare. A missing name never blocks a claim.

## When the build stops
The builder exits with `cannot build:` and the reason before it touches any database: a claim file that does not validate, a status other than accepted in `claims/accepted/`, a claim id that does not match its file name, or an entity whose label disagrees with the seeds. The defect is in the claim file or the seeds, so report it to Graude with the message; do not patch the builder around it. A new node label or edge type is a schema change and needs an issue and Rey's approval first.

See `references/kim-guide.md` for what the builder writes and the query pitfalls, and `references/claim-only-and-regrounding.md` for claims without a triple and re-grounded claims.

## After a main history rewrite
Rebase branches with `git rebase --onto origin/main <old base> <branch>` and push `--force-with-lease=<branch>:<old head>`; never merge origin/main into a branch based on old history. Verify only your files differ from origin/main.

## Explaining scripts for reviewers
When the user says they do not see why a file matters, add a module docstring covering WHY it exists (the drift or problem), WHAT it does, what it deliberately does NOT do, and safety; comment each function and write step. Comments only, no behaviour change; re-run tests after.

## Pitfalls
- A `cd` into a worktree that fails inside a `&&` chain lets later `cp`/`git` commands run in the shared checkout: verify `pwd` and `git status` there after any failed step, and undo strays.
- A worktree you thought stale may hold uncommitted drafts from an earlier interrupted attempt: inspect (and copy aside) before `worktree remove --force`.
- If a task asks for work already done and pushed, verify state (main head, claim files, live graph read-only) and report instead of redoing it.
