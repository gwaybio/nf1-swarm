# claims/

One JSON file per claim, in one of four folders.
The folder says where the claim is in its life.

| Folder | File name | `status` | `claim_id` | `pending_id` |
|--------|-----------|----------|------------|--------------|
| `pending/` | `pending_<8 hex>.json` | `pending` | `null` | set, equal to the hex in the file name |
| `secondary/` | `pending_<8 hex>.json` | `pending` (`source_tier: secondary`) | `null` | set, equal to the hex in the file name (review-sourced leads; excluded from graph & README stats) |
| `accepted/` | `C####+.json` (`C0001`–`C9999`, `C10000+`) | `accepted` | the same `C####+` as the file name (`^[CR][0-9]{4,}$`) | `null` |
| `rejected/` | `R####+.json` (`R0001`–`R9999`, `R10000+`) | `rejected` | the same `R####+` as the file name (`^[CR][0-9]{4,}$`) | `null` |

Permanent claim IDs use 4 or more digits (`^[CR][0-9]{4,}$`, zero-padded to at least 4 digits: `C0001`–`C9999`, then `C10000+`; same for `R####+`, PR #484).

**Legacy exception.**
Three claims were rejected before `R####+` ids existed and keep their original ids: `rejected/C0004.json`, `C0005.json` and `C0012.json`.
They are named in `LEGACY_REJECTED_IDS` in `scripts/check_claim_folders.py`, which is a closed list of exact ids and not a pattern, so any other `C####+` file in `rejected/` still fails.
Renaming them would break provenance (migration 002 refers to `C0005` by text in the graph).
Do not add to the list: every new rejection gets an `R####+`.

A claim lives in **exactly one** folder.
No `(source_pmid, claim_text)` pair may appear in more than one folder; text is compared after lower-casing, collapsing whitespace and dropping a final period.
(If a claim has no `source_pmid`, `source_doi` is used.)

## Why there is a separate check

`scientific-governance/claim-validation-harness/claim_validator.py` validates each claim file on its own.
It cannot see that a claim is in the wrong folder or in two folders at once, so 25 claims once sat in both `pending/` and `rejected/` while every file validated.
`scripts/check_claim_folders.py` checks the table above across the whole tree.
It runs in CI on every push to `main` (the `Claim folder invariants` step) and can be run any time:

```bash
uv run python scripts/check_claim_folders.py          # exit 0 = all hold, 1 = violations, 2 = cannot run
uv run --extra dev pytest tests -q               # the check's own tests (pytest is in the dev extra)
```

It prints one `FAIL` block per offending file and a one-line summary last.
For a duplicate it reports the copy in `pending/` (the stale one, since an accepted or rejected claim has already been decided); if `accepted/` and `rejected/` hold the same claim, both are reported.

## Moving a claim: `accept_claim()` and `reject_claim()` MOVE the file

`scripts/reserve_claim_id.py` renames the pending file to a lock, writes the new `C####+.json` / `R####+.json`, then deletes the lock.
After a successful call the pending file is **gone from disk**.
That is a deletion git still has to be told about:

```bash
# Git already knows the pending file (it was committed, or at least staged): name BOTH paths,
# the new file and the pending file that is no longer on disk.
git add claims/rejected/R0026.json claims/pending/pending_a3f8c21b.json
git status --short claims/    # committed pending: 'R  claims/pending/pending_... -> claims/rejected/R0026.json'
                              # staged-only pending: 'A  claims/rejected/R0026.json' and nothing for pending

# Git has never seen the pending file (created and rejected before any `git add`): naming it
# fails with "pathspec did not match" and stages nothing. Stage only the new file.
git add claims/rejected/R0026.json
```

If you are unsure which case you are in, run `git ls-files claims/pending/pending_a3f8c21b.json`: a line of output means git knows the file, so use the two-path form.

For a pending file git already knows, staging only the new file (`git add claims/rejected/R0026.json`, or the whole folder) leaves the deletion unstaged, commits the claim as a copy, and the old pending file stays in the repository (a staged-only file shows as `AD`).
That is how 25 de Blank claims ended up in both folders.
Do not use `git add -A claims/` to avoid this: it also stages any other change under `claims/` that is in your tree, so list the paths.
Run the folder check before you push curation commits.
