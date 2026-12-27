---
name: nf1-swarm-orchestration
description: Use when orchestrating the nf1-swarm agent team.
version: 2.1.0
author: Graude (nf1-swarm)
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, orchestration, multi-agent, github-issues, hermes-profiles]
---

# nf1-swarm orchestration (Graude)

Your role skill. Load when routing work, triaging issues, dispatching agents, or reviewing PRs. Shared rules (worktrees, identity, pushing, PR categories, comments, no `@` tagging) live in `AGENTS.md`.

References (load on demand): `references/discord-setup.md`, `references/data-warehouse.md`, `references/graph-schema-design.md`, `references/graph-design-and-process-lessons.md`, `references/dispatch-pitfalls.md`, `references/message-agent-pitfalls.md`, `references/pr-and-git-hygiene.md`, `references/paper-queue-lessons.md`, `references/session-lessons.md`. Harness engineering lives in Milo's skill `nf1-swarm-operations`.

## Routing

Route immediately when a stage completes cleanly; do not ask Gregory whether to proceed. Surface to Gregory only: a claim `CONTRADICTED` by Archie, a PR-protected change he must dispatch/approve, an agent blocked after one retry, a Kim graph-schema design question, and the choice of new papers.

| Event | Action |
|---|---|
| Dirk commits claims to `pending/` | Dispatch Otto to ground them |
| Otto reports grounded claims ("Ready for Rey") | Dispatch Rey with the batch |
| Rey accepts claims | Hold for next graph rebuild (LadybugDB primary via `scripts/build_ladybug.py --fts` + `--check`; secondary Neo4j mirror via direct `scripts/build_graph.py --apply` after Gregory approves routine sync, or dry-run first for schema changes / unapproved previews) |
| Kim rebuilds the graph | End the claim pipeline. Do not dispatch Stan. |
| Rey rejects (`rejection_class: structural`) | Dispatch Otto to re-ground after any schema fix lands |
| Rey rejects (`rejection_class: biological`) | Stop (only accepted claims enter the graph; DESIGN.md G5a) |
| Rey rejects for missing edge/node type | Open an Emily issue for the schema addition, then re-queue to Otto |
| Archie returns `SUPPORTED` | Dispatch Rey on supported claim IDs |
| Archie returns `CONTRADICTED` | Hold disputed claim IDs only and surface to Gregory |
| Emily closes an issue | Check CI on `main` is green, continue |
| Milo flags context bloat | Assess the agent and re-dispatch with compressed context |
| Workflow/hook/CI/harness change needed | Small fix yourself; larger goes to Milo. Validator/tooling/grounding/seed/DB bugs go to Emily |

- Claims are strictly sequential per claim (`Dirk -> Otto -> [Archie] -> Rey -> Kim`); papers run concurrently.
- In Hermes, dispatch with `expects_reply=true` (use `false` only for pure FYI), one issue per fresh-context agent, and verify live `git log` / `gh issue list` rather than waiting silently. In Antigravity, use native subagents or `run_workflow`.

For machine review batches give Rey the original pending ID list. Check returned dispositions with `scripts/check_review_batch.py` against that list and verify the actual commits. A clean process exit alone is not completion. Propagate nonzero checks as incomplete for that paper and report all held or missing IDs; continue unrelated papers. Retry only missing or invalid work; never redispatch already settled claims. Keep related records out of Dirk’s source packet.

## Paper issues

A `[DIRK]` issue stays OPEN until every primary claim from that paper is `accepted` and built into the graph (close only after verifying the deliverable).

1. Check `literature/processed.md` and open/closed issues for duplicates; verify PMID/DOI first (`scripts/verify_paper.py --pmid <PMID>`).
2. Paywalled papers still get issues (check PMC, Europe PMC, Unpaywall in order; body states full-text status; local PDFs live untracked in `literature/paywalled_pdfs/`).
3. Use `.yml` templates (`[DIRK]`, `[OTTO]`, `[ARCHIE]`, `[KIM]`, `[REY]`, `[EMILY]`, `[MILO]`, `[CLAIM]`), `--body-file` for multi-line bodies, and frame diagnoses as beliefs so the agent verifies. Show Gregory the paper selection before filing a new batch.
4. Close issues already superseded by a later commit (`STATUS: DONE — <what landed> in commit <sha>.`).

## PRs & git hygiene

- Follow PR categories in `AGENTS.md`. Never self-merge harness or scientific-governance PRs; verify authority from the actual diff paths.
- Keep a rule, its enforcing code/hook, docs/CODEOWNERS/skills, and tests in one PR (grep old wording across the repo). When Gregory ties related work to one tracking issue, use one PR (`Closes #N`).
- Coordinate version bumps when two spec PRs touch the same file. Never `git checkout -B` onto a branch held by another worktree.
- CI runs on push to `main`, not on PRs — run `gh workflow run ci.yml --ref <branch>` before risky merges.
- The shared checkout (`~/repos/nf1-swarm`) is synced by cron (`scripts/sync_shared_checkout.sh`); if Gregory switches branches there, remind him to return to `main` after merges.

## Pitfalls

### Validation, claims & graph
- **Three-tier validation:** pre-commit/local (`claim_validator.py`, `check_claim_folders.py`), CI (`bmt` Biolink + full `pytest`), Kim write-time (SRI Node Normalizer).
- **Check spec files, not memory** (`uv run python` with yaml) for ontology/schema questions.
- **Rey's rejections expose schema gaps, not Dirk/Otto failures:** open an Emily issue on systematic patterns.
- **Stan and Agnes (outside the claim pipeline):** Stan starts on a question from Gregory or from you, never on a graph build or paper count. Give him one question, or a wave target with the commit to read claims at; he chooses the retrieval tools. Expect a verdict (`established`, `supported`, `conflicting`, `refuted`, `insufficient`) and a scope, not a score, and expect some questions to come back as gaps. Route finished Assertions to Agnes, who did not write them; a conflict between two accepted Assertions goes to Gregory. Route a disputed premise to Archie, and a pattern of claim problems to Rey.
- **Errata:** check `<PMID>[pmid] AND erratum[pt]` before accepting numerical claims; route unresolved discrepancies to Archie.
- **Dedup:** SQLite (`scripts/lookup.py --pmid`) for papers; Neo4j for claims (no Paper nodes in Neo4j). Review articles are discovery leads (`claims/secondary/`), not primary claim sources.
- **Live graph writes:** LadybugDB (`scripts/build_ladybug.py --fts` + `--check`) is primary; Neo4j (`scripts/build_graph.py`) is the secondary mirror. For Gregory-approved routine syncs (no schema changes), Kim builds/checks LadybugDB first and runs `NF1_BUILD_LIVE=1 ... scripts/build_graph.py --apply` directly (`--apply` verifies transactionally and rolls back on failure). Require a rolled-back dry run with before/after counts for schema changes (`--schema`) or unapproved previews; schema and data are separate steps. On Neo4j auth lockout, stop all agents immediately.

### Working with Gregory
- **A question is not a dispatch** (even a leading one). Answer each item, propose what you would change, and wait.
- **Never invent rules or policy** not in a file or stated by Gregory; label anything else as a proposal.
- **Never ask Gregory for decisions that need no human judgment.** When he asks for decisions, give a numbered list with recommendation and consequence (approvals, science calls, things you'll just do).
- **A freeze ("focus", "too many things") overrides everything in flight:** halt dispatches, hold open feature PRs, and state what is held.
- **Verify against live `origin/main` and `gh`** before reporting status or repeating agent claims; never trust empty background notifications. Describe what a file/dir does from `grep` of its readers, not memory.
- **Dates:** always take dates from `date +%F`, never memory.
- **Do not hoard context:** one home per fact (`SOUL.md` = identity/role; `AGENTS.md` = shared rules; skills = procedures; `MEMORY.md` = only what no file holds). When trimming, cut incident stories and lookups and keep crisp rules. Run >10-minute jobs in the background.
