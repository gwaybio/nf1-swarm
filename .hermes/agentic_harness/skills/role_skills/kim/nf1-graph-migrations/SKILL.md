---
name: nf1-graph-migrations
description: Use when building or checking the LadybugDB (primary) or Neo4j (secondary) knowledge graph from claims.
---

# Building the graph (nf1-swarm, repo ~/repos/nf1-swarm)

The graph is a derived view (DESIGN.md G1, G9). Both derived graphs — **LadybugDB** (primary, embedded `.lbug` file built by `scripts/build_ladybug.py`) and **Neo4j** (secondary mirror, `bolt://localhost:7687`, built by `scripts/build_graph.py`) — are rebuilt in full from the seeds (`knowledge-graph/seeds/0*.cypher`) and `claims/accepted/*.json` deterministically via the shared `load_inputs()` / `make_plan()` pipeline. There is no incremental writer, no per-claim write, no `unique_on` key and no new migration: migrations 001 to 013 are the frozen record of how the graph was built before. Only accepted claims enter the graph (G5a); a rejected claim stays in `claims/rejected/`. Entity nodes are keyed on the CURIE in `id` (G3a). To change the graph, change the seeds or the claim files and rebuild; never write to either graph by hand.

## Per-task setup
- Work as AGENTS.md says (worktree, identity, explicit refspec, `[Kim]` comments). Neo4j: `NEO4J_URI` and `NEO4J_PASSWORD` from the environment, no default for either; do not guess the password after an auth failure.
- **Never push to another agent's branch**, even when asked to address review comments on it. A branch cut from a remote ref inherits it as upstream, so run `git branch --unset-upstream` right after `git worktree add`, push `refs/heads/<mine>:refs/heads/<mine>`, and check `git ls-remote origin <mine>`. For a change to someone else's PR, open your own branch stacked on theirs and tell Graude.
- If Graude's task arrived as a message to you, put the reply in your final answer instead of calling `message_agent`.

## Primary LadybugDB build (`scripts/build_ladybug.py`)
`scripts/build_ladybug.py` builds the primary derived graph (from `load_inputs()` / `make_plan()` in `scripts/build_graph.py`, Option A: per-label node tables + `REL TABLE GROUP`s) into a single embedded `.lbug` file (gitignored, default path in the script's docstring) without touching Neo4j or GitHub issues (~36s with `--fts`, ~37s `--check`):
- `uv run --extra ladybug python scripts/build_ladybug.py --fts` — atomic temp build, runs all 14 verification checks, builds the full-text index on `Claim.claim_text`, and swaps into `--output`.
- `uv run --extra ladybug python scripts/build_ladybug.py --check` — exit 1 if the existing `.lbug` file differs from a fresh build.
- Because the LadybugDB build is local and never touches live Neo4j, it does not require `NEO4J_URI`, `NEO4J_PASSWORD`, or `NF1_BUILD_LIVE=1`.
- Kim also co-governs read-only MCP oracle query and schema parity across LadybugDB and Neo4j (`scripts/mcp_oracle.py`) alongside Emily whenever node labels, edge types, or Cypher patterns change.

## Secondary Neo4j mirror (`scripts/build_graph.py`)
The script's docstring is the reference; read it first. Flags:
- No flag: a rolled-back dry run. It builds, checks and rolls back, then prints the report. Required for schema changes (`--schema`) or unapproved previews.
- `--apply`: builds, runs all 14 `verify(tx, plan)` checks inside the transaction, and commits only when every check passes (rolls back automatically if any check fails). `--schema` with `--apply` runs `knowledge-graph/schema/*.cypher` first.
- `--check`: exit 1 if the running graph differs from a fresh build (use for explicit drift audits).
- `--schema-only`: run the schema files alone and list what was dropped, created and kept.
- `--close-issues`: opt-in flag to run `scripts/close_graphed_issues.py` right after a live apply. By default `build_graph.py --apply` does **not** close issues inline; closing graphed `[DIRK]` issues is handled nightly at 1:00 AM MST (`08:00 UTC`) by `.github/workflows/daily-health.yml` (paced with `--max-close 250 --delay 1.5 --max-workers 1`).
- `NEO4J_URI` is explicit every time (the live mirror is `bolt://localhost:7687`). `--apply` and `--schema-only` on port 7687 also need `NF1_BUILD_LIVE=1`; rehearse schema changes on a scratch instance first.
- **Order (3× speedup for approved routine syncs):**
  1. Build and check LadybugDB first (`uv run --extra ladybug python scripts/build_ladybug.py --fts` and `--check`).
  2. For Gregory-approved routine syncs (no schema changes), run `NEO4J_URI=bolt://localhost:7687 NF1_BUILD_LIVE=1 uv run python scripts/build_graph.py --apply` directly (~1× pass instead of 3× `dry-run` → `--apply` → `--check`), since `--apply` already executes all 14 `verify(tx, plan)` checks transactionally and rolls back on failure.
  3. For schema changes (`--schema`) or unapproved previews, run a rolled-back dry run first and send the report to Graude (Graude's rule is to ask Gregory first) before `--apply`. Use `--check` for explicit drift audits.

## Reading the report
Look at the failed checks first, then at the nodes built with an `id` only (no name): their names come from the seed node, else `knowledge-graph/seeds/entity_names.csv`. Report them to Graude. Counts by label and type are the before/after you compare. A missing name never blocks a claim.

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
