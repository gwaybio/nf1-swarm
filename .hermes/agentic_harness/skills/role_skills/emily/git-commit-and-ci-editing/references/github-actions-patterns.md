# GitHub Actions Patterns

## Per-job concurrency groups

A shared top-level `concurrency: group: ci-${{ github.ref }}` with
`cancel-in-progress: true` cancels ALL jobs on a new push. If one job is fast
(~30s) and another is slow (~90s — e.g. Docker image pull), rapid pushes always
cancel the slow job.

Fix: **remove the top-level concurrency block** and add per-job `concurrency:`
under each job's `runs-on:` line:

```yaml
jobs:
  validate:
    runs-on: ubuntu-latest
    concurrency:
      group: ci-validate-${{ github.ref }}
      cancel-in-progress: true

  graph-health:
    runs-on: ubuntu-latest
    concurrency:
      group: ci-graph-${{ github.ref }}
      cancel-in-progress: true
```

## Caching a Docker image across runs (general pattern)

If a workflow ever requires a Docker image, pulling fresh each run adds ~60–120s. Cache as a tar file; place immediately
after the step that sets the image tag in `$GITHUB_ENV`:

```yaml
- name: Cache Docker image
  uses: actions/cache@v4
  with:
    path: /tmp/service-image.tar
    key: service-${{ env.IMAGE_VERSION }}

- name: Load or pull Docker image
  run: |
    if [ -f /tmp/service-image.tar ]; then
      docker load -i /tmp/service-image.tar
    else
      docker pull example/service:${{ env.IMAGE_VERSION }}
      docker save example/service:${{ env.IMAGE_VERSION }} -o /tmp/service-image.tar
    fi
```

Version in cache key ensures a version bump invalidates the cache automatically.

## Permissions for jobs that commit and push

Default `GITHUB_TOKEN` is read-only; `git push` returns 403 without this:

```yaml
jobs:
  my-job:
    runs-on: ubuntu-latest
    permissions:
      contents: write
```

Job-level `permissions:` overrides the repo default — no Settings change needed.

For cron/schedule workflows (no auto CI on push), trigger a dispatch run after the fix:
```bash
gh workflow run <workflow>.yml --repo <owner>/<repo> --ref main
gh run list --repo <owner>/<repo> --workflow <workflow>.yml --limit 3
gh run watch <run-id> --repo <owner>/<repo> --exit-status
```

## Webhook/Discord notifications

Use `env:` to resolve GHA expressions before they hit shell quoting:

```yaml
- name: Notify Discord on failure
  if: failure()
  env:
    WEBHOOK: ${{ secrets.DISCORD_WEBHOOK_URL }}
    RUN_URL: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}
  run: |
    curl -s -X POST "$WEBHOOK" \
      -H 'Content-Type: application/json' \
      -d "{\"content\": \"CI failed\\nRun: ${RUN_URL}\"}"
```

- Skip dependabot PRs: `if: github.actor != 'dependabot[bot]'` on the job.
- Keep messages short: what failed + one direct URL.

## Dependabot PR review

1. `gh pr diff <N> --repo <owner>/<repo>` — accept if only version-pin changes.
2. CI only triggers on `push: branches: [main]`, not on PR branches — "no checks
   reported" on the branch is expected.
3. `gh pr merge <N> --squash --subject "ci: bump <actions> vX→vY"`
4. Watch post-merge run: `gh run watch <id> --exit-status`

## PR review when gh credentials = required approver

When `gh pr create` runs under the same credentials as the CODEOWNERS approver,
the PR is authored by them — GitHub blocks self-approval. If the repo has no
branch protection requiring a formal review, the owner can merge directly from
the GitHub UI without a separate approval step. Check:
```bash
gh api repos/<owner>/<repo>/branches/main/protection  # 404 = no protection
```

TCB and fast-path files can go in the same PR — Gregory reviews the whole diff,
and fast-path files don't add a blocking gate.

## Retroactively removing @-mentions from comments

`gh issue edit` only edits the issue body. To patch an already-posted comment:
```bash
gh api repos/<owner>/<repo>/issues/comments/<id> -X PATCH -f body="...clean body..."
```

## Merging a PR that conflicts with main

When `gh pr merge` returns "not mergeable: merge commit cannot be cleanly created":
1. Checkout the branch locally: `git checkout <branch>`
2. Stash any unstaged changes: `git stash`
3. `git rebase origin/main` — resolve conflicts one at a time
   - For `uv.lock` conflicts: `git checkout --theirs uv.lock && git add uv.lock`
   - For `pyproject.toml` conflicts: resolve manually (keep both sides' dep additions),
     then `uv lock` to regenerate the lockfile
   - `GIT_EDITOR=true git rebase --continue` to skip editor prompts
4. `git push origin <branch> --force-with-lease`
5. Retry `gh pr merge`

## GitHub data in scripts: always paginate

`gh issue list --limit N` is a cap, not a page size: past N results it silently truncates. For anything that must be complete:
```bash
gh api --paginate 'repos/<o>/<r>/issues?labels=<l>&state=all&per_page=100' \
  --jq '.[] | select(.pull_request|not) | {...}'
```
The issues endpoint also returns PRs — filter them with `select(.pull_request|not)`. Let any fetch failure raise so a partial import is never published as complete.

Issue-form issues store fields in the body as `### Label\n\nvalue` (blank optional fields render `_No response_`); parse that layout in addition to inline `KEY:value` text, and test against the real template, not a hand-written sample.
