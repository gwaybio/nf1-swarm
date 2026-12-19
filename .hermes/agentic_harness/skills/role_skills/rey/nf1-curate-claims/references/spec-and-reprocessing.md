# Rey — Spec PRs, Reprocessing Merges, and Seed/Schema Notes

Load this reference ONLY when writing a scientific-governance spec PR, merging a reprocessing branch, recovering from a history rewrite, or reviewing seed/schema rules.

## Scientific-governance spec changes

Changes under `scientific-governance/scientific-claim-rules/` and `claims/schema.json` require a PR (never direct push to `main`):

1. Work on a named branch (e.g., `spec/<topic>`). Rey writes YAML spec changes; Emily writes validator/schema code; Kim writes graph migrations. Gregory dispatches review and merges — never self-merge.
2. When stacking branches, push each branch to its own remote ref. If two PRs bump the same version line, merge `main` into the second branch after the first merges (no rebase/force-push), keep both changes in logical order, and bump the version past both.
3. Bump `version` and `last_reviewed` (always from `date +%F`, never memory). State decisions and downstream agent tasks in the commit message / PR body.
4. For breaking rules, use a machine-readable `enforcement: WARN` block in the contract (with `applies_to` and behavior fields), re-ground affected accepted claims, migrate the graph, then promote to `FAIL`.
5. Run `uv run pytest tests/code scientific-governance -q` before pushing; grep `tests/` and `scientific-governance/` before deleting any YAML key.

## Merging a paper reprocessing branch

1. Create a fresh worktree from `origin/main` and cherry-pick **only** claim files (`git checkout origin/dirk/<branch> -- claims/accepted/ claims/pending/ claims/rejected/ claims/secondary/`) — never pull in stale non-claim files.
2. Review accepted-claim edits: changes must make claims more accurate and stay strictly within `source_quote`. Keep accurate `source_quote`s on rejected claims.
3. Review Dirk's classification (`CONFIRMED`/`CORRECTED`/`UNSUPPORTED`/`MISSED`) and Archie's verification comment, validate, commit, push, and delete the merged remote branch (`git push origin --delete dirk/<branch>`).

## Post-history-rewrite recovery

If `main` history is rewritten, never `git pull` or `git merge origin/main` into old history: `git fetch origin`, remove the old worktree, and recreate it from `origin/main`. After any rebase, check `claims/pending/` vs `claims/accepted/` with `scripts/check_claim_folders.py` so stale pending copies are not resurrected.

## Drug node schema & seed edges

- `Drug` nodes in `node_schemas.yaml` (v2.0) require `id` (ChEBI CURIE, e.g., `CHEBI:90227`) and `name`; `chebi_id` and `chembl_id` are optional.
- Seeds (`knowledge-graph/seeds/`) hold entity scaffolding, definitional edges (`ENCODES`, `PART_OF`), and the two FDA drug approvals. Do not modify or delete seed edges without Gregory's approval.
