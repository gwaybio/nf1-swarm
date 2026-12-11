---
name: nf1-swarm-orchestration
description: Use when orchestrating the nf1-swarm agent team.
version: 2.0.0
author: Graude (nf1-swarm)
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, orchestration, multi-agent, github-issues, hermes-profiles]
---

# nf1-swarm orchestration (Graude)

Your role skill. Load it when you route work, triage or open issues, dispatch an agent, review a PR or set up a profile. Shared rules (worktrees, identity, pushing, PR categories, comments, tagging) are in AGENTS.md and are not repeated here. Science tasks have their own role skills.

References: `references/discord-setup.md`, `references/data-warehouse.md` (SQLite lookup layer), `references/graph-schema-design.md`, `references/graph-design-and-process-lessons.md` (CI, `gh` token, graph process), `references/dispatch-pitfalls.md` and `references/message-agent-pitfalls.md` (dispatch), `references/pr-and-git-hygiene.md` (stacked PRs, rewriting main, cleaning a drifted checkout), `references/paper-queue-lessons.md` (paper lookup and queue), `references/session-lessons.md`. Harness engineering (profile files, skill layout, the Curator, scheduled jobs) is in Milo's skill `nf1-swarm-operations`: its hermes-profile-setup, skill-layout-and-splitting and context-refresh-and-curator references, read with `skill_view` and `file_path`.

## Routing

Route immediately when a stage completes cleanly; do not ask Gregory whether to proceed. Surface to Gregory only: a claim CONTRADICTED by Archie, an agent-harness or scientific-governance PR he must dispatch, an agent blocked after one retry, a Stan confidence divergence that changes a curation decision, a Kim design question that changes the graph schema, and the choice of new papers.

| Event | You do |
|-------|--------|
| Dirk commits claims to `pending/` | Message Otto to ground them |
| Otto reports grounded claims ("Ready for Rey") | Message Rey with the whole batch |
| Rey accepts claims | Nothing per claim. Accepted claims reach the graph at the next rebuild (`scripts/build_graph.py`, Kim runs it, Gregory approves the live apply); ask for a rebuild when a batch has accumulated or Gregory asks |
| Kim rebuilds the graph | Message Stan if a claim has 3 or more independent supporting DOIs; the builder's own checks cover `HAS_SUBJECT`/`HAS_OBJECT` and the absence of `ABOUT` |
| Rey rejects, the `rejected` event has `rejection_class: structural` | Message Otto to re-ground after any schema fix lands |
| Rey rejects, the `rejected` event has `rejection_class: biological` | Nothing for Kim: only accepted claims enter the graph (DESIGN.md G5a); the claim stays in `claims/rejected/` and git history |
| Rey rejects for a missing edge or node type | Open an Emily issue for the schema addition, then re-queue to Otto |
| Archie returns SUPPORTED | Message Rey to proceed |
| Archie returns CONTRADICTED | Hold and surface to Gregory |
| Emily closes an issue | Pull, check CI is green, continue |
| Milo flags context bloat | Assess the agent, re-send with compressed context |
| A workflow, hook, CI or agentic-harness change is needed | Make it yourself if small; dispatch Milo for anything larger. Validator, claim-tooling, grounding, seed and database bugs go to Emily |

- Dispatch work with `expects_reply=true`; use `false` only for pure FYI. With `false` the agent cannot hand findings back and the pipeline stalls silently.
- Agents often finish without messaging. After dispatching, poll `git log --oneline -5` and `gh issue list` and route on what you find; do not wait for a message.
- One issue per message to a fresh-context agent, unless Gregory sequences two tasks (send TASK 1 / TASK 2).
- `message_agent` refuses a send to an agent whose last message was "no reply needed": tell the user it is unsent and fold the content into the next dispatch.
- Claims are strictly sequential per claim (Dirk, Otto, Archie if needed, Rey, Kim, Stan); papers and claims run concurrently. Do not wait for one paper to finish before assigning the next. The label shows the stage.
- Agents report to Graude, Graude routes. Issues are the record, not the routing channel.

## Paper issues

A `[DIRK]` paper issue stays OPEN until every claim from that paper is `accepted` and a graph build contains them, including structural-rejection loop-backs. Close it only then, after reading the deliverable and not just the last comment.

1. Check `literature/processed.md` and open and closed issues for duplicates. Verify the PMID/DOI before opening (`scripts/verify_paper.py --pmid <PMID>`, or `--doi`, `--search`); a mismatch means the PMID is wrong.
2. A paywalled paper still gets an issue. Check PMC esearch, Europe PMC, Unpaywall in order; the body states the full-text status; Dirk waits for the `ready` label; the PDF goes in `literature/paywalled_pdfs/` (untracked). Recipe in `references/paper-queue-lessons.md`.
3. Use the structured `.yml` template for the assigned agent. Title: `[AGENT] Short description — PMID:XXXXXXXX`; structured fields in the body. Prefixes: `[DIRK]` `[OTTO]` `[ARCHIE]` `[STAN]` `[KIM]` `[REY]` `[EMILY]` `[MILO]` `[CLAIM]`.
4. Write your diagnosis as belief, not fact, so the agent verifies it.
5. Multi-line bodies: `--body-file <path>`; inline quoting double-escapes newlines. Labels must exist before `gh issue edit --add-label` (`gh label create`).
6. Show Gregory the paper selection before filing a batch of `[DIRK]` issues.
7. Triage: close issues already done by a later commit (`gh issue close N --comment "STATUS: DONE — <what landed> in commit <sha>."`); re-label stale `[INFRA]` issues to `[EMILY]`.

## PRs

Categories are in AGENTS.md. Open the PR with what changed and why; Gregory dispatches and decides. There is no "Emily reviews first" and no Rey review step. You never self-merge a harness or governance PR. Authority is path-scoped: check the actual files in the diff.

- A rule, its enforcing hook, the docs and CODEOWNERS, and the tests that pin them change in one PR (test the hook with the sandbox in `tests/code/test_push_guard.py`). A policy change must be propagated to everything that states it: grep the old wording across docs, workflows, templates, hook, CODEOWNERS, every agent's soul and skills, and open issues. Verify a skill's description of a CI job or hook in the workflow file.
- When Gregory ties related work to one tracking issue, keep one PR that says `Closes #N` and fold the others into it.
- Two spec branches that bump the same version number collide: tell the second author which version to use.
- Stacked PRs, rewriting main (only on Gregory's explicit go) and cleaning a drifted checkout: `references/pr-and-git-hygiene.md`.
- Never `git checkout -B <name>` onto a branch another worktree holds (Gregory's checkout included): the pointer moves and that worktree shows phantom modifications. Commit from a differently named local branch and push `<local>:<remote>`.
- The shared checkout is the live directory for every agent's soul, role skill and AGENTS.md. `scripts/sync_shared_checkout.sh` (cron) keeps it at main, and only that job and Gregory update it: the role-skill locks make an agent's `git pull` there fail. While Gregory has it on another branch the cron skips it and agents load that branch's unmerged files, so ask him to pull after a merge and say so.

## Context

Read live state (`gh`, `git`) at session start; the nightly briefing files are script output nobody loads. You cannot type `/new`: only Gregory opening a new Bot Chat resets an agent's context (`session_search(profile='<agent>', sort='newest')` shows freshness; `/compress` on compressed context degrades). Signs of degradation: unfiltered tool output, issue titles formatted as paragraphs, ignored template fields. Stop, tell Gregory to type `/new`.

## Adding a new agent

`hermes-profile-setup.md` in Milo's skill `nf1-swarm-operations`; `scripts/check_profiles.py` proves it. `message_agent` returns "No teammate named X" until the daemon has loaded the profile.

## Pitfalls

### Validation and environment
- **The validator runs twice:** after Dirk (schema, contract, rubric) and after Otto (also CURIE format, predicate in `edge_constraints.yaml`, `related_nodes`). A claim can pass the first and fail the second. Validation is three-tier: pre-commit (CURIE, schema), CI (`bmt` Biolink vocabulary), Kim's write time (SRI Node Normalizer).
- **`claim_validator.py` scans every pending, accepted and rejected claim on every run.** CI runs only on push to main, never on PRs (Gregory does not want a PR trigger); run `gh workflow run ci.yml --ref <branch>` before a risky merge. When main is red, check whether every recent run fails on the same test before blaming the latest commit. A test that pins an exact claim roster fails on every valid curation: assert a property and prove it can fail.
- **Neo4j lockout recovery:** stop neo4j, wipe the system db and `transactions/system`, `neo4j-admin dbms set-initial-password`, restart. On repeated auth failures stop all agents; lockout compounds.
- **"Is there an X that fits?" is answered from the spec files, not memory** (`uv run python` with yaml; system Python lacks it). Biolink 4.4.4: `negated` maps to `result_polarity: negative`; primary versus aggregator knowledge source maps to `source_tier` (`references/graph-schema-design.md`).

### Claims and graph
- **Claim IDs are two-stage:** Dirk writes `pending_<8hex>.json`; Rey's `accept_claim` / `reject_claim` assign `C####` / `R####`.
- **Rey's rejections expose schema gaps, not Dirk or Otto failures:** open an Emily issue on a systematic pattern. An agent declining a task because it would create a false graph statement is reporting a schema gap: add it as a question on the open design issue and keep the claims held.
- **For Stan, N_effective matters more than N_total.** Same-trial claims are correlated (`independence_flags`); `confidence_score` stays null below 3.
- **Check for published errata before accepting a numerical claim** (`<PMID>[pmid] AND erratum[pt]`); route unresolved discrepancies to Archie.
- **Paper deduplication uses SQLite (papers only, `scripts/lookup.py --pmid`); claim deduplication uses Neo4j.** No Paper nodes in Neo4j (`references/data-warehouse.md`).
- **Per-file validation cannot catch cross-folder defects:** after bulk curation, check no claim is in both `pending/` and `rejected/`.
- **Review articles are discovery tools, not claim sources** (`references/paper-queue-lessons.md`).
- **Before anything touches the live graph, get a rolled-back dry run with before/after counts and ask Gregory;** the builder's dry run is the default and the live port needs `NF1_BUILD_LIVE=1`; schema and data are separate steps (Neo4j cannot mix them), so ask for both. Rare facts get the simplest representation: count instances before proposing structure (`references/graph-design-and-process-lessons.md`).
- **When dispatching grounding while a spec PR is open, name what is held:** tell Otto which pending claims to skip and to leave gaps rather than force the nearest predicate; scan the batch for negation words first.

### Working with Gregory
- **A question is not a dispatch, even a leading one or a list of discussion points.** Answer each item, say what you would change, and wait; when he says "do it" or answers the open choices, execute the whole plan in one pass and report.
- **Never state a rule, boundary or fact about the swarm that is not in a file or said by Gregory;** check AGENTS.md, souls, CODEOWNERS, and call anything else a proposal. Do not write hedges about undecided policy into docs.
- **Never ask Gregory for decisions that need no human judgment.** When he asks for the decisions you need, give a numbered list with a recommendation and consequence, grouped as approvals, science calls and things you will just do. When he answers by number, record every "hold off" and dispatch only the approved items.
- **A freeze ("focus", "too many things") overrides everything in flight:** no dispatches, hold open functionality PRs, say what is held. Work one topic at a time when he says "separately".
- **If a noun is ambiguous ("snapshots", "backups"), say which thing you took it to mean before answering at length.**
- **"Make this an issue" means file only.** **"Add this need to the open issue that covers it, or open one"** means search open issues by title, body and comment text first, comment on the best fit, open a new one only if none discusses it, and do not close a stale-looking issue that carries the comment.
- **Describe what a file or directory is for from what reads it** (`grep` for readers and workflow steps), not from its README or the issue that created it.
- **Do not hoard context.** When asked to trim a skill or memory, cut lookups, fix recipes and incident stories and keep rules. Do not propose extra harnesses, review passes or briefing files for a cleanup; prefer the plainest mechanism and do not add checks Gregory declined.

### Verification
- **Verify a claim against its source before repeating it or deciding on it.** After an agent reports cleanup done, verify on `origin/main`. Status tables come from live `gh` and `git` reads on `origin/main`, unverified items marked; re-read PR state before listing "waiting on Gregory" (he merges between turns).
- **A background notification with empty output carries no report:** read the result from GitHub (newest `[Agent]` comment, branch log, PR head and checks).
- **Agents write future dates from memory:** tell spec writers to take dates from `date +%F` and report the output.
- **A journal page returning 403 to curl may still be readable through `web_extract`.**
- **Run anything that may pass ~10 minutes in the background** (a `hermes curator run --consolidate` can pass the 600s tool timeout and be killed with no report); split big multi-file edit scripts into smaller commands so each commits and verifies on its own.

### Harness
- **One home per fact:** soul = identity, role, the agent's own rules; AGENTS.md = shared rules, no role lists; skills = procedures; MEMORY.md = only what no other file holds. MEMORY.md is the file nobody reviews (not in git, agent-written, loaded every session): audit it for stale facts and defaults.
- **AGENTS.md reaches an agent only if `terminal.cwd` is the repo.** Keep it short.
- **The Curator sees only real skill directories local to a profile;** repo skills are pruned and trimmed by PR (`context-refresh-and-curator.md` in Milo's skill). Role skills are locked per profile; agent skills are written through `skills.create_dir`; never leave a local copy of a repo skill (it shadows the repo one).
- **Architecture diagram:** `uv run --extra docs python docs/make_architecture_diagram.py --output docs/architecture.png`; check every label in the generator against the repo first, then read the PNG back for overlap. Do not file diagram PRs unilaterally.
- **Delete backups and trial copies you made once the work lands;** git is the backup. Hermes keeps its own `.curator_backups`; mention them rather than assume they are gone.
