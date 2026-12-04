# Agent procedures (read on demand)

Detail that `AGENTS.md` points to. It is not loaded into every session; open the section you need.

## Merging a PR and cleaning up its branch

**Whoever merges a PR deletes its branch.** While a linked worktree holds the PR branch, do NOT use `gh pr merge --delete-branch`: gh removes the worktree and force-deletes the local branch, and a commit that was never pushed becomes unreachable. Instead: (a) first compare `git rev-parse <branch>` in the worktree with `gh pr view N --json headRefOid`; they must be equal (nothing unpushed); (b) merge, then confirm with a fresh `gh pr view N --json state` that the state is `MERGED` (`gh pr merge` can only enable auto-merge or queue the PR, and deleting the branch of a PR that is still open closes it: if the state is not `MERGED`, keep the branch and wait); (c) delete the remote branch (`git push origin --delete <branch>`); (d) remove the worktree (`git worktree remove <path>`; git will not delete a branch a worktree still holds); (e) delete the local branch with `git branch -d <branch>`. A squash merge leaves the branch's commits outside `main`, so `-d` refuses with "not fully merged"; that is expected. Before `git branch -D <branch>`, repeat the comparison from (a) (`git rev-parse <branch>` against a fresh `gh pr view N --json headRefOid`), because a commit added after (a) would be lost: run `-D` only when the two values match; if they differ, stop and report the unpushed commit. If a human merged your PR, still clean up your own worktree and local branch, running (a) first. Verify the merge with a fresh `gh pr view N --json state,mergedAt` before saying it is done.

## PR scope: a rule, what enforces it, and the data it needs go in one PR

CodeRabbit reviews each PR on its own and cannot see a fix that lives in a sibling PR. A spec PR that declares a rule the validator does not yet enforce draws a finding that "fixed in the other PR" never closes, and the other PR gets findings about code that is already merged. So:

1. **A spec or contract change, the validator code that enforces it, and its tests go in one PR**, even when two agents write the pieces. One agent owns the PR; any other agent may add commits to that branch when the owner and/or Graude agree (a dispatch from Graude can name the branch). Merge main in, never rebase; push a fast-forward with the full refspec; tell the owner what you added. Adding commits to someone's branch without that agreement is still a process break.
2. **Data the new rule would fail must be fixed first or in the same PR.** If a rule would turn the current corpus red, the claim or graph fix merges before the rule, never after. State the expected corpus effect (which files fail on main, which on the PR) in the PR body.
3. **A claim change that needs a graph migration carries the migration.** The migration is generated from the claim files, so it goes on the same branch (or its PR links it and says which merges first).
4. **Avoid stacking PRs on each other's branches.** If you must: merge main into the base branch first, so the stacked PR's diff does not carry work that is already on main. GitHub merges a stacked PR together with every open PR below it, into main: do not use the merge button on the top PR. To land the top PR into its base branch only, fast-forward the base branch to the top PR's head (the head must contain the base head), with Gregory's approval.

## CodeRabbit review process

When CodeRabbit posts review comments on a PR:

1. **Reply inline on each thread** — use the GitHub API `in_reply_to` field to reply directly under the CodeRabbit comment. Start with `[AgentName]`.
2. **Do NOT resolve threads yourself** — leave them unresolved. CodeRabbit re-reviews the new commits and resolves threads itself when satisfied.
3. **Do NOT dismiss CodeRabbit's review** — let it re-trigger naturally on each new push.
4. If a CodeRabbit comment is wrong or not applicable, reply explaining why and leave it for CodeRabbit to resolve.
5. **"Outside diff range" comments are findings too — you must handle them.** CodeRabbit cannot post inline on lines outside the PR's diff, so it puts those findings in the *body* of a review, under "Outside diff range comments (N)". They have no thread: nothing to reply to, nothing for CodeRabbit to resolve or track, and they are easy to miss because thread-based queries do not return them. They are often the important ones (on PR #78: a broken import that crashed a script, stale examples in agent guides). They are also spread across *several* review objects on a PR, not just the latest, so scan all of them.

   List them (replace `PR`):

   ```bash
   PR=78
   gh api graphql -f query="{repository(owner:\"gwaybio\",name:\"nf1-swarm\"){pullRequest(number:$PR){reviews(last:100){nodes{author{login} body}}}}}" \
     --jq '.data.repository.pullRequest.reviews.nodes[] | select(.author.login=="coderabbitai" and (.body|test("Outside diff range"))) | .body' \
     | sed 's/<[^>]*>//g' \
     | grep -oP '(Critical|Major|Minor|Trivial|Nitpick)\s*·\s*[^\n]{5,160}?\s*·\s*[\w./-]+:\d+' | sed 's/  */ /g'
   ```

   This prints one line per finding (`severity · title · file:line`). The full text and a "Prompt to fix issue" block are in the review body; open the review on GitHub for detail rather than dumping whole bodies into your context (they run to tens of thousands of characters).

   Because nothing resolves them, **you** keep the record. For each finding, do one of: fix it in this PR; open an issue and link it; or explain why it does not apply. Then post **one PR-level comment** starting with `[AgentName]` that lists every outside-diff finding with its disposition:

   ```
   [Emily] Outside-diff findings (CodeRabbit), disposition:
   | file:line | severity | disposition |
   |---|---|---|
   | validate_accepted_claims.py:24 | Major | fixed in abc1234 |
   | KIM_GUIDE.md:54 | Minor | tracked in #85 |
   | approval_checker.py:28 | Minor | not applicable: <reason> |
   ```

   Do this before reporting the PR ready. Do not reply to these findings inside an unrelated thread, and do not resolve anything on CodeRabbit's behalf.

The flow is: push fix → reply inline → CodeRabbit re-reviews → CodeRabbit resolves. Agents bypassing this flow by self-resolving threads skip CodeRabbit's re-check.

## Commit identity: how it works

**Never run `git config user.name` or `git config user.email`.** All worktrees share one `.git/config`, so that setting is last-writer-wins: another agent's value silently replaces yours and your commit is attributed to them (this happened on PR #91). Instead:

This uses `extensions.worktreeConfig` and `git config --worktree`, which outranks the shared config and is written by nobody else. Alternatively, set `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` in the environment of the single commit command.

**This is enforced, not trusted.** The commit-msg hook (`scripts/enforce_coauthor.sh`) refuses a commit when the author or committer is not a swarm identity, when the committer is not the agent running the shell (taken from `HERMES_HOME`), or when the trailer is missing. Gregory's own commits, made outside an agent session, are exempt. If a commit is refused, the message says what git would have used and the one command that fixes it. Check afterwards with `git log -1 --format='%an <%ae>'`. Never use `--no-verify` on a bot commit.

If the shared `.git/config` still carries an old `user.name`/`user.email`, remove it once: `git config --local --unset-all user.name; git config --local --unset-all user.email`.

## Dirk: PDF extraction extras

**Literature extras (Dirk only):** PDF extraction via `literature/text_cleaner.py` requires `marker-pdf`. Install once with `uv sync --extra literature`. **Model weights licence:** marker downloads weights from datalab.to on first use. Those weights are under the datalab.to MODEL_LICENSE (AI Pubs Open Rail-M) — free for research/personal use and startups < $5M; commercial use requires a paid licence. Do NOT redistribute the downloaded weights. Code is Apache 2.0.
