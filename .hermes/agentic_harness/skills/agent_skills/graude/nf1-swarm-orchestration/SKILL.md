---
name: nf1-swarm-orchestration
description: Use when orchestrating the nf1-swarm agent team.
version: 1.0.0
author: Graude (nf1-swarm)
platforms: [linux]
metadata:
  hermes:
    tags: [nf1-swarm, orchestration, multi-agent, github-issues, hermes-profiles]
---

# nf1-swarm Orchestration

## When to Use

Load this skill whenever acting as Graude: opening or triaging GitHub issues,
routing work to agents, proposing a spec change via PR, or setting up a new
agent profile. Not needed for science tasks (reading papers, graph queries) —
those have their own skills.

AGENTS.md loads into every session once `terminal.cwd` is the repo; `.hermes/context.md` never auto-loads, so read it by hand. This skill covers workflow
patterns and pitfalls, not the codebase map.
See `references/hermes-profile-setup.md` for safe profile file list.
See `references/discord-setup.md` for Discord gateway + GitHub notifications setup.
See `references/data-warehouse.md` for the SQLite lookup layer schema, agent query interface, and reading_queue.json design.
See `references/graph-schema-design.md` for the dual-encoding typed-edge schema design, literature basis, Stan's aggregation query patterns, and gap discovery Cypher patterns.

## Autonomous routing triggers

Route immediately when a stage completes cleanly. Do not ask Gregory whether to proceed — that is friction, not caution. Gregory is the PI, not the dispatcher. Only surface to Gregory when:
- A claim is CONTRADICTED by Archie (science judgment needed)
- A change to the agent harness or scientific governance needs a PR he dispatches
- An agent is blocked and cannot self-resolve after one retry
- Stan flags a confidence divergence that changes a curation decision
- Kim raises a design question (new edge type, new node type) that changes the graph schema

**Stage completion → immediate next action:**

| Event | Graude does immediately |
|-------|------------------------|
| Dirk commits claims to pending/ | Message Otto to ground them |
| Agent completes a stage AND messages Graude | Route to next stage immediately — the Hermes message is the trigger, not git polling. If an agent completes without messaging, the pipeline stalls until Gregory prompts. |

**CRITICAL: always use `expects_reply=true` when dispatching work tasks.** Only use `expects_reply=false` for pure FYI notifications (e.g. 'Neo4j is back up', 'stop retrying'). With `expects_reply=false`, agents cannot hand their findings back to Graude — the pipeline stalls silently and findings are lost until manually recovered from session history. If an agent has results to report, the message MUST be expects_reply=true. |
| Otto commits grounded claims OR posts STATUS on issue saying 'Ready for Rey' | Message Rey immediately with the full batch — do not wait for Gregory |
| Rey accepts claims | Message Kim to write to graph |
| Kim commits migration | Message Stan if N≥2 supporting DOIs exist; confirm Claim→entity edges use `HAS_SUBJECT`/`HAS_OBJECT` (ABOUT is retired in edge_constraints.yaml v2.0) |
| Rey rejects for missing edge/node type | Open Emily issue for schema addition; re-queue claim to Otto after fix |
| Rey rejects with `rejection_class: structural` | Message Otto to re-ground after any needed schema fix lands |
| Rey rejects with `rejection_class: biological` | Message Kim to write to graph as `status: refuted` |
| Archie returns SUPPORTED | Message Rey to proceed with curation |
| Archie returns CONTRADICTED | Surface to Gregory, hold for judgment |
| Emily closes an issue | Pull, verify CI green, continue |
| Milo flags context bloat | Assess agent state, re-send with compressed context |

Do not wait for Gregory to say "route it now." If the stage is done and clean, route.

**Agents often do not message back after completing work.** Do not block on a reply. After dispatching a task, check `git log --oneline -5` and `gh issue list` proactively — agents push commits without sending completion messages. The pipeline stalls when Graude waits for a Hermes reply that never comes. Poll the repo to discover completion, then route immediately.

## Two-channel architecture (fundamental)

**GitHub issues** = the durable record of a paper or claim: what was done, IDs, decisions, and questions whose answers belong on the record. Not rigidly "status only" (Gregory loosened this).

**Hermes `message_agent`** = dispatch, handoffs, quick questions. Agents message Graude, Graude routes.

Do not duplicate the same content in both channels.

## Context hygiene

Read live state (`gh`, `git`) on session start — do not rely on `swarm_memory/graude_briefing.md` (it is a script output nobody loads).

| Mechanism | What it fixes | When |
|-----------|--------------|------|
| Milo nightly script (GitHub Action) | writes a briefing + digest files; no model, no agent loads them | 02:00 UTC nightly |
| `/compress` | trims current session context | manually or auto |
| `/new` | full context window reset | manually |

**Context reset for bot agents:** Graude cannot type `/new`. The only way to genuinely reset a bot agent's context is for Gregory to open a new Bot Chat with that profile — a Hermes message telling the agent to "start a new session" has no effect. Use `session_search(profile='<agent>', sort='newest')` to check freshness (0 messages = fresh). `/compress` on an already-compressed context degrades — do not repeat it.

**Signs of degradation:** tool outputs printed unfiltered, issue titles formatted as paragraphs, template fields ignored or misused. Stop immediately, commit memory notes, dispatch Milo to clean up malformed artifacts, and tell Gregory to type `/new`.

See `references/session-lessons.md` for session-level operational lessons.
See `references/context-refresh-and-curator.md` for what the Curator and the nightly script actually do, how to run the Curator safely, and how to schedule a nightly context-refresh job.

## Paper issue lifecycle
A `[DIRK]` paper issue stays OPEN until every claim from that paper has `status: accepted` AND Kim has written them all to the graph. It is not closed at Dirk's extraction commit, Otto's grounding commit, or Rey's curation. Close only when the pipeline is fully complete for all claims from that paper — including any structural-rejection loop-backs. Agents post STATUS comments at each stage as the audit trail.
1. Check `literature/processed.md`, open issues, and closed issues for duplicates before creating. **Always verify PMID/DOI before opening any [DIRK] issue** — use `scripts/verify_paper.py --pmid <PMID>` (or `--doi`, `--search`). A mismatch means the PMID is wrong — search by title.
   **A paywalled paper still gets an issue.** Check PMC esearch, Europe PMC, Unpaywall in order; body states full-text status; Dirk waits for the `ready` label; PDF → `literature/paywalled_pdfs/`. See `references/paper-queue-lessons.md` for the full lookup recipe and API pitfalls.
   Always use `--body-file <path>` for multi-line issue bodies — shell-inline quoting double-escapes newlines.
2. Use the structured `.yml` template for the assigned agent — never the old `.md` templates.
3. Title prefix signals who acts: `[DIRK]`, `[OTTO]`, `[ARCHIE]`, `[STAN]`, `[KIM]`, `[REY]`, `[EMILY]`, `[MILO]`, `[CLAIM]`.
4. Include Graude's diagnosis in the issue body — agents should verify it, not blindly trust it.
5. **Never @tag anyone anywhere in GitHub** — not in issue bodies, comments, PR descriptions, or titles. No agent handles, no GitHub usernames, no @graude. @tags send email notifications to real users regardless of context. Refer to people and agents by name in plain prose when needed. The issue title prefix and labels identify the responsible party.

### Triaging stale issues
1. Run `gh issue list --state open` to get current state.
2. For each open issue, check whether the described work is already in `git log --oneline` or the codebase. Close as DONE with the relevant commit noted if it is.
3. Re-label `[INFRA]` issues to `[EMILY]` — infrastructure work has an owner now.
4. Relabeling requires labels to exist first: run `gh label create "engineering" ...` before `gh issue edit`.

### Closing issues
```bash
gh issue close <N> --comment "STATUS: DONE — <what landed> in commit <sha>."
```

## PR authority chain

Changes fall into three categories (AGENTS.md "Pull requests"):
1. **Agent harness** needs a PR: `AGENTS.md` and `.hermes/` (souls, skills, profile files). `.hermes/agentic_harness/skills/` has no CODEOWNERS owner, so Emily or Rey may merge a skill PR.
2. **Scientific governance** needs a PR: `scientific-governance/scientific-claim-rules/`, `claim-validation-harness/`, `approved-graph-snapshots/`, `claims/schema.json`, `.github/CODEOWNERS`.
3. **Everything else** (claims, graph, tooling, CI, docs, seeds, scripts) may be pushed straight to main; the engineering harness catches problems.

Open the PR with what changed and why; Gregory dispatches review and decides. There is no "Emily reviews first" step and no Rey review step; do not operationalize reviewers. The pre-push hook refuses a push to main that touches category 1 or 2; `NF1_ALLOW_MAIN_PUSH=1` for one push needs Gregory's approval. Never tag anyone in an issue or PR.

Note the folder was renamed from `testing/`. The mapping:
- `testing/specs/` → `scientific-governance/scientific-claim-rules/` — normative rules: valid claim definition, edge types, evidence rubric, node schemas
- `testing/harness/` → `scientific-governance/claim-validation-harness/` — enforcement scripts that check claims and graph against the rules
- `testing/approved/` → `scientific-governance/approved-graph-snapshots/` — known-good graph state snapshots; regressions detected by comparison
- `testing/acceptance/` → `scientific-governance/required-graph-assertions/` — specific must-always-be-true graph assertions

| Path | Route |
|------|-------|
| `AGENTS.md`, rest of `.hermes/` (souls, profiles) | PR; Gregory decides |
| `.hermes/agentic_harness/skills/` | PR; no owner, Emily or Rey may merge |
| Everything else | Direct push to main |


- **All GitHub comments must begin with `[AgentName]`.** Every issue comment, PR comment, or inline review reply posted by any agent must start with `[Graude]`, `[Dirk]`, `[Otto]`, etc. as the very first token. This is a mandatory historical artifact — all agents post under Gregory's GitHub account, so the attribution is the only way to know which agent wrote what. No exceptions, including PR review comments.

Graude never self-merges a harness PR. When a rule needs changing, open a branch and write the PR; never tag anyone.

## Concurrency model

Claims are strictly sequential per claim (Dirk → Otto → Archie? → Rey → Kim → Stan). Across claims and papers, all agents work concurrently. Track via open issue labels — the label shows pipeline stage, the assignee shows who is active.

Do not wait for one paper's full pipeline to complete before assigning the next paper.

## Adding a new agent

1. `mkdir -p /home/gway/.hermes/profiles/<name>` and copy `config.yaml` from an existing profile (stays local, never committed).
2. Patch the model block — set `default`, `provider`, `base_url` together in the `model:` section. The template has BOTH a `provider:` key at line ~113 AND a `base_url:` key at line ~117; patch both in place or comment them out rather than adding new ones above. Duplicate `provider:` or `base_url:` keys cause the YAML parser to log a warning, the terminal tool to silently break, AND the gateway to skip the profile entirely with 'Skipping broken secondary profile'. Check with `grep -n '^  provider:\|^  base_url:' config.yaml` after patching — there must be exactly one of each.
3. Write `SOUL.md`, `profile.yaml`, `gitconfig` (see `references/hermes-profile-setup.md` for safe files and checklist).
4. Add `[commit] template = ~/repos/nf1-swarm/.github/commit_template.txt` to the `gitconfig` — this applies the co-author trailer automatically on every commit.
5. Copy the three safe files into `~/repos/nf1-swarm/.hermes/profiles/<name>/` and commit alongside updates to AGENTS.md, `.hermes/context.md`, and `bot_identities.md`.
6. `message_agent` returns "No teammate named X" until the Hermes daemon has loaded the profile. If the first message is cancelled ("never answered: the request was cancelled"), the most likely cause is the agent launched on the wrong model. Fix the `config.yaml` model block and resend.

## Commit co-authorship convention

Every bot commit must carry `Co-authored-by: Gregory Way <gregory.way@gmail.com>`. All agent `gitconfig` files point to `~/repos/nf1-swarm/.github/commit_template.txt`. When using `-m`, append the trailer manually.

**CRITICAL — shared identity:** All agents share one `.git/config`. Set identity PER COMMIT via env vars:
```bash
GIT_AUTHOR_NAME="<Agent> (nf1-swarm)" GIT_AUTHOR_EMAIL=<agent>@nf1-swarm.bot \
GIT_COMMITTER_NAME="<Agent> (nf1-swarm)" GIT_COMMITTER_EMAIL=<agent>@nf1-swarm.bot \
git commit -m "..."
```
Verify with `git log -1 --format='%an <%ae>'` before pushing. See `references/pr-and-git-hygiene.md` for full branch/worktree hygiene.

## Pitfalls

### Validation & environment
- **Validator runs at two distinct points** — after Dirk commits (pre-grounding: JSON schema + contract + rubric), and after Otto commits (post-grounding: also checks CURIE format, predicate in edge_constraints.yaml, related_nodes non-empty). Claims can pass the first and fail the second. Otto runs `uv run python scientific-governance/claim-validation-harness/claim_validator.py` before pushing.
- **Validation is three-tier:** Tier 1 (pre-commit, offline) = CURIE + JSON schema; Tier 2 (CI, `bmt`) = Biolink predicate vocab; Tier 3 (Kim write-time) = SRI Node Normalizer. All via `uv run python` in the project `.venv`.
- **`pyproject.toml` is the single environment manifest.** Never `pip install` ad-hoc outside the venv.
- **Neo4j password from `NEO4J_PASSWORD` env var only.** On auth failure stop and tell Gregory. GitHub Actions secret must match local. Lockout recovery: stop neo4j, wipe system db + transactions/system, `neo4j-admin dbms set-initial-password`, restart. Stop ALL agents immediately when repeated auth failures hit — lockout compounds.
- **`claim_validator.py` scans every pending, accepted and rejected claim file on every run:** each push to main (`ci.yml`) and daily (`daily-health.yml`). Trigger a branch run with `gh workflow run ci.yml --ref <branch>` before merging.
- **CI runs only on push to main (`ci.yml`), never on PRs, and Gregory does not want a PR trigger** (a minute per small bot PR). Main going red unnoticed is handled by surfacing main's CI status in a nightly report and by running `gh workflow run ci.yml --ref <branch>` before a risky merge, not by adding a PR trigger. When main is red, check whether every recent run fails on the same test before diagnosing the latest commit. See `references/graph-design-and-process-lessons.md` for CI troubleshooting, concurrency-groups fix, `gh` token/permissions.
- **A test that pins an exact claim roster fails on every valid curation.** Assert a property, not a list, and prove the test can still fail by mutation.

### Agent scope and routing
- **Agent scope is strict:** Emily makes no claim decisions; Graude makes no claim decisions. Claim accept/reject → Rey. Re-grounding → Otto.
- **A question about capability is not an instruction to act, and neither is a list of discussion points.** Answer each item, say what you would change, and wait for the go; if the user then says "do it" or answers the open choices, execute the whole plan in one pass and report what changed.
- **Do not write hedges about undecided policy into docs** ("this rule is being revisited"). Either record the user's decision or leave the old text and say so in the reply.
- **Never ask Gregory for decisions that don't require human judgment.** Surface only: CONTRADICTED claims, agent-harness and scientific-governance PRs, unresolvable blockers, new paper selection.
- **Agents do not message each other — they message Graude, Graude routes.** Issues are the durable record, not the routing channel. See `references/message-agent-pitfalls.md` and `references/dispatch-pitfalls.md`.
- **`message_agent` refuses to send to an agent whose last message was 'no reply needed'.** Tell the user the message is unsent; fold content into the next dispatch.
- **Dispatch one issue per message to a fresh-context agent.** Exception: when Gregory explicitly sequences two tasks, send TASK 1 / TASK 2 in one message.
- **Gregory's "focus / do too many things" freeze overrides everything in flight.** Send no dispatches; hold open functionality PRs; say what is held.
- **Work one topic at a time when Gregory says "separately" or "one at a time".**

### Claims and graph
- **Claim ID architecture (two-stage):** Dirk deposits as `claims/pending/pending_<8hex>.json`. Rey calls `accept_claim` → `claims/accepted/C####.json` or `reject_claim` → `claims/rejected/R####.json`. `reserve_claim_id()` is deprecated.
- **Biological rejections go to Kim as refuted — never discarded.** Only `rejection_class: structural` loops back to Otto.
- **Rey rejections expose schema gaps, not Dirk/Otto failures.** Open an Emily issue immediately on a systematic rejection pattern.
- **N_effective matters more than N_total for Stan.** Same-trial claims are correlated; flag in `independence_flags`. `confidence_score` stays null below N_effective 3.
- **Always check for published errata before accepting numerical claims.** Search PubMed for `<PMID>[pmid] AND erratum[pt]`; route unresolved discrepancies to Archie.
- **Paper deduplication uses SQLite (papers only); claims deduplication uses Neo4j.** No Paper nodes in Neo4j. Agents call `scripts/lookup.py --pmid <PMID>`. See `references/data-warehouse.md`.
- **Per-file validation cannot catch cross-folder defects.** After bulk curation commits, verify no claim lives in both `claims/pending/` and `claims/rejected/`.
- **Review articles are primary literature discovery tools, not claim sources.** See `references/paper-queue-lessons.md` for the full review-article design.
- **Before applying anything to the live graph, get a rolled-back dry run with before/after counts and ask Gregory.** Never run bootstrap for one step. See `references/graph-design-and-process-lessons.md`.
- **Rare facts get the simplest representation.** Count instances before proposing structure. See `references/graph-design-and-process-lessons.md`.
- **"Is there an X that would fit?" is answered from the spec files, not memory.** Load edge types with `uv run python` (yaml); system Python lacks yaml.
- **Biolink 4.4.4:** `negated` boolean → `result_polarity: negative`; `primary knowledge source` vs `aggregator knowledge source` → `source_tier`. See `references/graph-schema-design.md`.

### GitHub and issue hygiene
- **Never @tag real GitHub users** — sends email. All agent coordination via `message_agent`.
- **All comments begin with `[AgentName]`.** All agents post under Gregory's GitHub account; this is the only attribution.
- **Labels must exist before `gh issue edit --add-label`.** Run `gh label create` first. Repo labels: `paper`, `dirk`, `emily`, `kim`, `rey`, `otto`, `milo`, `archie`, `stan`, `pending`, `claim`, `engineering`, `graph`, `memory`, `infrastructure`.
- **Issue title is a short label, not a data record.** Format: `[AGENT] Short description — PMID:XXXXXXXX`. Structured fields in the body.
- **"Make this an issue" means file only.** Do not message agents, edit claims, or start the work.
- **"Add this need to the open issue that covers it, or open one" means search first:** scan open issues by title, body AND comment text for the topic (the directory name, the script name), read the hits, comment on the best fit with what was verified, and open a new issue only if none discusses it. Do not close a stale-looking issue that carries the new comment.
- **Describe what a directory or file is for from what reads it, not from its README or the issue that created it.** `grep` for readers and for the workflow steps that run it; docs routinely promise more than the code does.
- **A policy change must be propagated to everything that states it.** Grep the OLD wording (e.g. the retired review tool, the old protected-path term) across the repo docs, workflows, issue templates, shared skill, souls, hook and CODEOWNERS, AND every agent's local skills under `~/.hermes/profiles/*/skills` (`hermes -p <agent> curator backup` first; archive a skill that exists only for the retired process). Update the enforcing hook and its tests in the same PR as the doc. Re-audit open issue bodies and already-dispatched instructions too. The same audit applies to any agent name: grep every place it is named (soul, profile.yaml, issue templates, guides, diagram, CITATION) and check each against the soul and AGENTS.md for role, tags (`@name` placeholders), team lists and stated mechanics. A skill's description of how a CI job or hook works is a claim too; verify it in the workflow file.

### PRs and git
- **PR authority is path-scoped, not person-scoped.** Check the actual files in the diff against the three categories.
- **Two spec branches that bump the same version number collide.** Tell the second author the version to use; have them merge main after the first lands.
- **Keep a rule, its enforcement, and the data it needs in one PR.** See `references/dispatch-pitfalls.md` for stacked-PR and ordering rules.
- **When the user ties related work to one tracking issue, keep one PR that says `Closes #N`.** Fold sibling PRs into it (cherry-pick onto its branch, close the other with a pointer, delete its branch) and keep adding later edits to the same branch.
- **A hook, its docs, CODEOWNERS and its tests change together.** Changing a push rule in AGENTS.md without the pre-push hook leaves the hook blocking what the doc allows, and the hook's path regex must list the same paths as CODEOWNERS; test the hook with the real-git sandbox in `tests/code/test_push_guard.py`.
- **Never use GitHub's merge on a stacked PR targeting its base branch only.** See `references/pr-and-git-hygiene.md` for the fast-forward workaround.
- **Rewriting main only on Gregory's explicit go.** See `references/pr-and-git-hygiene.md`.
- **Emily owns dependabot PRs** — she reviews and merges after CI is green.
- **Graude never commits from the shared checkout.** Use a worktree; at minimum run `git branch --show-current` first.
- **The shared checkout is the live role-skill, soul and AGENTS.md directory for every agent.** Each profile's `skills.external_dirs` is its `role_skills/<agent>` folder there, and the live `SOUL.md` files are symlinks into it. Agent skills are the exception: they load and are written through `skills.create_dir` in the `nf1-swarm-agent-skills` worktree. Lag fix: `scripts/sync_shared_checkout.sh` (crontab, 5-min, fast-forward only; it logs and skips a checkout that is dirty or not on main). Gregory may switch branches there; while he does, every agent loads that branch's unmerged souls and AGENTS.md, so say so when his checkout is off main.
- **Never `git checkout -B <name>` onto a branch another worktree has checked out** (Gregory's main checkout included): the branch pointer moves and that worktree's files silently stay on the old commit, showing as dozens of phantom modifications. Commit from a differently named local branch and push it to the PR's remote branch name (`git push origin <local>:<remote>`); the other checkout then just shows 'behind' and updates with `git pull --ff-only`. To clean a drifted copy: confirm the index equals an older commit on the remote branch and that no commits or untracked files are missing, then `reset --hard` to the remote tip and set the upstream.

### Operational discipline
- **A question is not a dispatch, even a leading one.** "Why not X?" gets an answer; act only on lines Gregory words as instructions.
- **Verify a claim against its source before repeating it or building a decision on it.** Never relay unchecked into an issue or to Gregory.
- **Write Graude's diagnosis as belief, not fact** — so agents verify rather than inherit a wrong assumption.
- **Never state a rule, boundary or fact about the swarm that is not written in a file or said by Gregory.** Check AGENTS.md, souls, CODEOWNERS; if it is not there, say it is a proposal.
- **Status / readiness tables:** build from live `gh` and `git` reads on `origin/main`. Mark anything unverified. Before listing "waiting on Gregory", re-read its PR state — he merges between turns.
- **After an agent reports cleanup done, verify on `origin/main`** and check naming/ID invariants before telling the next agent its check will pass.
- **A background-delivery notification with empty output carries no report.** Read the result from GitHub (newest `[Agent]` comment, branch log, PR head and checks).
- **Tell spec-writing agents to take dates from `date +%F` and report the output.** Agents write future `last_reviewed` from memory.
- **When Gregory asks for "the decisions you need from me", give a numbered list** with recommendation and consequence, grouped: approvals / science calls / things Graude will just do.
- **When Gregory answers a decision list by number, record every 'hold off' and dispatch only the approved items.**
- **Show Gregory the paper selection before filing a batch of `[DIRK]` issues.** Propose the list and selection rule first.
- **Before closing an issue as done, read the deliverable, not just the last comment.**
- **A journal page returning 403 to curl may still be readable through `web_extract`.** Try before declaring a page unreadable.
- **PDF extraction: use mature open-source tools.** Recommended: `marker` (datalab-to/marker, restrictive MODEL_LICENSE — add notice). Alternatives: `pymupdf`, `docling`. PMC HTML: `web_extract` already handles cleaning.
- **Do not hoard context.** When asked to trim a skill or memory, cut lookups (standard syntax, fix recipes, incident stories) and keep only rules. Do not propose extra harnesses, review passes or briefing files for a cleanup; Gregory reads that as hunger for context.
- **Run anything that may exceed ~10 minutes in the background** (a `hermes curator run --consolidate` on a large skill can pass the 600s tool timeout; a foreground run is then killed with no report). Check the result afterwards from the skill diff and `hermes curator ledger`.
- **Split big multi-file edit scripts into several smaller commands.** One large heredoc that touches many files is held for approval and can time out unrun; small steps (rule + hook + tests, then souls and skills, then docs) each commit and verify on their own.
- **The Curator only edits real skill directories local to one profile.** It cannot see symlinked directories, and skills in `skills.external_dirs` or `skills.create_dir` are read-only to it (tested; see `references/context-refresh-and-curator.md`). Repo-resident skills are pruned and trimmed by PR, not by the Curator.
- **Skills live in the repo, one live copy.** Role skills under `.hermes/agentic_harness/skills/role_skills/<role>/`, agent skills under `.../agent_skills/<agent>/`. Each profile's `skills.create_dir` points at its own agent-skills folder in the `nf1-swarm-agent-skills` worktree, so a created or patched skill lands in git. Never leave a local copy of a repo skill in a profile: the local one shadows the repo one.
- **One home per fact across the four always-loaded files.** Soul = identity, role, the agent's own rules; AGENTS.md = mission-first rules every agent shares (no role lists, no schema, no per-agent rules); skills = procedures; MEMORY.md = only what no other file holds (Hermes tells the model to skip anything already in SOUL.md or AGENTS.md). MEMORY.md is the one file nobody reviews (not in git, written by the agent, loaded every session): audit it for stale facts, defaults and false claims about how Hermes loads things. Gregory can steer it with `memory.write_approval`, `hermes journey list/edit/delete`, the char limits, or by editing the file.
- **Souls live in the repo, not the profile.** `~/.hermes/profiles/<agent>/SOUL.md` is a symlink to `.hermes/profiles/<agent>/SOUL.md` in the shared checkout. Change souls via PR on the repo file. Write teammates by name with no pronouns; keep volatile facts (counts, PR numbers) out of souls.
- **AGENTS.md reaches an agent only if `terminal.cwd` is the repo.** `cwd: "."` resolves to home. Set via `hermes -p <agent> config set terminal.cwd <repo>`; applies at next gateway start. Keep AGENTS.md short. The four always-loaded layers are SOUL.md, MEMORY.md, USER.md, AGENTS.md, and skills (on demand).
- **Prefer the plainest mechanism; do not add checks Gregory declined.** Persistent infrastructure problems get a one-line fix at the cause, not a new process.
- **An agent declining a task because it would create a false graph statement is reporting a schema gap.** Verify, add it as a question on the open design issue, keep claims held.
- **When dispatching grounding while a spec PR is open, name what is held.** Tell Otto which pending claims to skip and to leave gaps rather than force the nearest predicate. Scan batch for negation words before sending.
- **Architecture diagram:** regenerate with `uv run --extra docs python docs/make_architecture_diagram.py --output docs/architecture.png` (matplotlib is the optional `docs` extra; one environment only), then read the PNG back with vision for overlap and stale labels. Check every label in the generator against the repo before regenerating; it once asserted jobs and bots that did not exist. A markdown-native (mermaid) diagram suits a small picture such as the claim path; the 30-box infrastructure view needs the PNG. Do not file diagram PRs unilaterally.
- **Delete the backups and trial copies you made once the work lands.** Old souls, pre-trim files and comparison copies left in cache or memory get found later and read as current; git history is the backup for repo files. Hermes's own `.curator_backups` snapshots persist per profile and hold old skill versions, so mention them rather than assume they are gone.
- **Readiness audit before scaling extraction.** See `references/paper-queue-lessons.md`.
- **Prefer the simplest representation; `pyproject.toml` is the authority; `gh` needs `GH_TOKEN` and explicit `permissions:` in Actions.** See `references/graph-design-and-process-lessons.md`.
