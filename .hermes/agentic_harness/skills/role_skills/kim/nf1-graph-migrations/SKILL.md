---
name: nf1-graph-migrations
description: Use when writing accepted NF1 claims to Neo4j.
---

# Writing accepted claims to Neo4j (nf1-swarm, repo ~/repos/nf1-swarm)

## Per-task setup
- `git config user.name "Kim (nf1-swarm)"; git config user.email "kim@nf1-swarm.bot"`, then `git pull origin main`. Unrelated uncommitted files from other agents may exist: `git stash -u` before pull, pop after; never commit them.
- Run Python only with `uv run python` (neo4j, pyyaml in project .venv); never pip install or make a private venv. Neo4j: bolt://localhost:7687, password from the `NEO4J_PASSWORD` env var. Repeated wrong-password attempts trigger an auth rate limit, so do not guess; ask Graude.
- Newer process: work in your own worktree (`git worktree add ~/repos/nf1-swarm-kim -b feat/kim-<desc> origin/main`); the shared checkout stays on main, never `git checkout` there. Commit with `SKIP=install-commit-msg-hook`, add the trailer manually, and set identity per commit via `GIT_AUTHOR_NAME/EMAIL` and `GIT_COMMITTER_NAME/EMAIL` env vars (not `git config`).
- NEVER push to another agent's branch (e.g. a spec/code PR branch), even when asked to address review comments on it. The repo has `push.default=upstream`, so a branch created from a remote ref inherits that ref as upstream and a plain `git push` lands on it silently. Right after `git worktree add`, run `git branch --unset-upstream`, push with explicit `git push origin refs/heads/<mine>:refs/heads/<mine>` (never `-q`), check `git ls-remote origin <mine>`, then open a separate PR stacked on theirs naming who owns the related one. If the user directly asks for a change on someone else's PR, still prefer your own branch, and tell Graude if you did otherwise.
- Prefix your GitHub comments and replies with `[Kim]`.
- Commit message must end with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`. Push with `git push origin HEAD:main` (or the branch under review).
- After finishing, send Graude a brief Hermes message (done, flags, next stage ready) IN ADDITION to the GitHub STATUS comment; without it the pipeline stalls. If Graude's task arrived as a message to you, put that reply in your final answer instead of calling message_agent.
- Spec files moved under `scientific-governance/scientific-claim-rules/` (edge_constraints, node_schemas, claim_contract); check there if `testing/specs/` is missing them.
- GitHub comments: prefix `STATUS:`, never use @handles. Agent coordination only via Graude; when the task came from Graude via message, put the reply in the final answer.

## Migration procedure
1. Read claims/accepted/<id>.json. Only accepted claims.
2. One migration per source paper: `knowledge_graph/migrations/NNN_<ids>_<paper>.cypher` (next number after highest). Use a throwaway generator script in the scratch dir; never edit a migration after it ran.
3. Statements: MERGE Publication (pmid; ON CREATE SET title/year/journal/first_author/doi), MERGE Claim (SET all properties incl. curation_date), EXTRACTED_FROM edge, then ABOUT edges to entities.
4. Entity MERGE keys come from testing/specs/node_schemas.yaml unique_on (Gene.symbol, Disease.name, Phenotype.hpo_id, Drug.name, Protein.name), NOT the CURIE. Resolve CURIE to name via OLS4 and HGNC REST (rest.genenames.org); store the CURIE as a property (e.g. Disease.mondo_id). Reuse existing seed nodes.
5. Use ABOUT for claim-to-entity edges even if related_nodes says ENCODES/FOUND_IN (edge_constraints.yaml only allows those between entity types). Skip Mutation links whose identifier is a gene CURIE, and yeast Genes (Gene requires hgnc_id); report skips to Graude.
6. No semicolon inside string literals or comments (bootstrap splits on semicolons; check_cypher.py flags strings).
7. Dual encoding (current schema): per claim also write Claim props from semantic_triple (subject, subject_id, predicate, object, object_id), HAS_SUBJECT/HAS_OBJECT edges, and one coalesced typed edge per (subject, predicate, object, result_polarity) with `claim_ids` and `n_claims`. Set claim_ids, then `WITH r`, then set n_claims (same-SET size() is one step stale). Guard append with `CASE WHEN c.claim_id IN coalesce(r.claim_ids, [])`. Skip the direct edge when the triple violates edge_constraints from/to or an endpoint (yeast gene) has no node. Read `result_polarity` from `semantic_triple`, default positive; for object-form predicate_mapping entries store only `biolink_predicate`, qualifiers as flat edge properties (null for unset keys so `SET r +=` clears stale ones). Details in references/kim-guide.md.
8. Seeds recreate nodes every bootstrap and bootstrap reruns ALL migrations, so migrations that merge or delete (e.g. apoc.refactor.mergeNodes) must be idempotent, and any MERGE on a typed edge must include polarity once polarity exists, or a rerun attaches claims to the wrong-polarity edge.
9. Verify: `uv run python testing/harness/check_cypher.py`; `uv run python knowledge_graph/seeds/bootstrap.py | grep -c WARNING` must be 0 (bootstrap only prints errors as warnings); `uv run python testing/harness/approval_checker.py`; count nodes/edges via neo4j driver (Cypher needs `AS n`).

## Test before committing
Run the full migration (twice, to prove idempotence) and any new Cypher pattern inside `session.begin_transaction()` ... `tx.rollback()`, comparing before/after counts, then run bootstrap twice for real. Drive large migrations from a generator script that reads claim JSON rather than hand-writing Cypher. Comments in migration files also must not contain semicolons.

## Backfill and writer design (goal: every claim has equivalent fields)
The user wants all claims backfilled whenever a field is added. Prefer a committed generator driven by claim JSON plus a declarative field map (JSON path, default) over hardcoded per-claim Cypher, using `UNWIND $rows ... SET c += row.props`; add a conformance query that fails when any Claim lacks a mapped field. Neo4j has no null properties, so write defaulted fields (e.g. polarity) explicitly and treat unset optionals as absent. Commit the generator; scratch dirs are pruned. The live claim writer (references/kim-guide.md) must run all writes in one `session.begin_transaction()` and `.consume()` each statement; a field-mapping change needs an edge-level refresh of `biolink_predicate`/qualifiers because rerunning the claim writer only touches edges the claim lands on.

## State-reconciliation migration after a spec change
When a spec change (new predicates, polarity, mappings) lands after earlier migrations ran, write ONE generated migration that reconciles the live graph with `claims/accepted/`, not per-field patches. Commit the generator (`scripts/generate_graph_backfill.py`) and regenerate; do not hand edit the output. Per accepted claim: SET the flattened triple and polarity on the Claim (match `status: 'accepted'`); delete HAS_SUBJECT/HAS_OBJECT that no longer match the current triple; remove the claim from any direct edge that is not its current (subject, predicate, object, polarity) and keep emptied edges with `n_claims = 0` (they may be seed edges); MERGE the polarity-keyed edge; stamp default polarity on every edge of changed-mapping types and refresh `biolink_predicate` plus qualifiers on them. Diff each claim's triple in the JSON against what the last migration hardcoded: regrounded claims (e.g. retired predicate split into new ones) are stale in the live graph even if the task names only a few claims. Verify in rolled-back transactions: run twice (identical counts), store a scratch negative and positive claim on the same triple (two edges, positive claim_ids unchanged), and run the OLD migration then the new one (bootstrap order) to prove both converge to the same state. Then apply in one transaction, compare before/after counts and each graph claim against its JSON, and re-apply to confirm no change. Snapshot Claim nodes and direct edges to a file first; `backup_graph.sh` stops the shared Neo4j service, so do not run it without asking. Use one driver connection from the env var and stop on any auth failure.

## Claim-only claims, regrounding, scratch tests
See references/claim-only-and-regrounding.md (claim-only writer path, running the guide code in a rolled-back tx, targeted generator use, missing-node handling, emptied-edge policy).

## Applying a migration to the live graph
Apply ONLY the named migration file through your own driver, never bootstrap.py or a directory replay (that also applies held migrations). Steps: confirm main has the file and generator `--check` passes; rolled-back dry run capturing before/after; then in the committed transaction re-read the live pre-state and abort if it differs from the dry run's pre-state; commit; re-read in a read transaction and compare to the dry-run after-state; run it a second time to prove idempotence. Never fall back to a default password: read `os.environ["NEO4J_PASSWORD"]` with no default and report on the issue if unset. A held migration means the graph lags claim files, so read-only tools should say so.

## Merging onto another agent's branch (only when authorized)
When the lead says a teammate's PR branch may take your commit: `git worktree add --no-track -b <mine> <path> origin/<theirs>`, merge origin/main (no rebase), cherry-pick your commit, regenerate and byte-compare generated files (the header derives its number from the OUTPUT FILE NAME, so name any temp copy identically), check ancestry with `merge-base --is-ancestor`, push `refs/heads/<mine>:refs/heads/<theirs>`, read the output, delete your superseded remote branch.

## Read-only graph tooling
Scripts that only query (e.g. as-of-year slices) use one `session.execute_read`, require the env password, and date claims via Publication year through EXTRACTED_FROM because Claim nodes store no source_year. Seed edges with no claims but an `approval_date` are dated by it (and the output must say so); seeds with neither are undated, outside any slice. Put the pure slicing/planning logic in a function that takes plain data so it can be unit tested without a database.

## Drift between claim files and graph
Migrations hardcode claim text, so later edits to claims/accepted never reach the graph. Use a dry-run-by-default sync script (`--apply` to write, one transaction, accepted claims only, only the one property, re-read after) rather than hand SETs. Claim nodes do not store `source_quote`, and stored `notes` drift too: report that instead of silently widening scope.

## Combined seed + migration apply
Seeds load only at bootstrap, so a seed change does not reach the live graph on its own. When told to apply seed file(s) plus a migration: byte-check both against what was tested, rolled-back dry run, abort if live counts differ from the earlier before-column, then apply both files' statements in ONE committed transaction (never bootstrap), re-check, run again for idempotence. Seed statements are MERGE/SET/REMOVE so replaying them is safe.

## After a main history rewrite
Rebase branches with `git rebase --onto origin/main <old base> <branch>` and push `--force-with-lease=<branch>:<old head>`; never merge origin/main into a branch based on old history. Verify only your files differ from origin/main.

## Explaining scripts for reviewers
When the user says they do not see why a file matters, add a module docstring covering WHY it exists (the drift or problem), WHAT it does, what it deliberately does NOT do, and safety; comment each function and write step. Comments only, no behaviour change; re-run tests after.

## Pitfalls
- A `cd` into a worktree that fails inside a `&&` chain lets later `cp`/`git` commands run in the shared checkout: verify `pwd` and `git status` there after any failed step, and undo strays.
- A worktree you thought stale may hold uncommitted drafts from an earlier interrupted attempt: inspect (and copy aside) before `worktree remove --force`.
- If a task asks for work already done and pushed, verify state (main head, claim files, live graph read-only) and report instead of redoing it.

## Refuted claims
Write status=refuted only for rejection_class biological, no ABOUT edges, EXTRACTED_FROM plus optional CONTRADICTS. C0004 was marked biological but its reasons were structural; ask Graude before writing.
