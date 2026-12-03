# Reprocessing / worktree lessons (nf1-swarm)

- Work in your own worktree off origin/main (scripts/new_worktree.sh dirk <branch> if present, else `git worktree add ~/repos/nf1-swarm-dirk -b <branch> --no-track origin/main`). A worktree branch tracking origin/main + push.default=upstream makes a plain `git push` target main; always `git push origin <branch>`. Remove the worktree and delete the local branch after merge.
- Commit identity via GIT_AUTHOR_*/GIT_COMMITTER_* env (Dirk (nf1-swarm) <dirk@nf1-swarm.bot>), `SKIP=install-commit-msg-hook`, Co-authored-by: Gregory Way trailer in message.
- Validator path: scientific-governance/claim-validation-harness/claim_validator.py; also `uv run python scripts/check_claim_folders.py`. claim_text max 500 chars (schema).
- source_quote must be ONE contiguous span of the PMC XML text after whitespace normalisation (<=1000 chars). Joining non-adjacent fragments fails Archie's verbatim check. PMC tables flatten with no space between bullets ("present:• Six"). Check with ET itertext of the efetch db=pmc XML.
- Editing an existing claim's field: replace only that line in the JSON text and assert all other keys unchanged; never re-dump (keeps diffs minimal).
- Before extracting numbers: PubMed efetch ErratumIn check. NEJM/PMC pages are behind Cloudflare; do not bypass; ask for human-supplied text.
- Consensus/review papers: separate RECOMMENDATION vs PROCESS DATA vs restated-from-cited-study (secondary, not primary). Delphi participation counts were later rejected as non-claims; do not extract them. Recommendations capped expert_opinion strength 2.
- Quote must support every element of claim_text; if the lead-in and the item are not contiguous, drop the lead-in-dependent clause from claim_text rather than splice.
- Do not message Graude via message_agent when replying to a Graude message; the final reply is the report. GitHub comments: prefix [Dirk], no @-tags.
