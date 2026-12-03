# Agent Protocol — nf1-swarm

This document is the operational contract for the nf1-swarm agent team. All agents must read and follow it.

## Roles

### Graude (Orchestrator)
- Owns the GitHub issue tracker as the task board
- Assigns work to specialists via GitHub issues tagged with agent name
- Never does science directly — delegates to specialists
- Checks for duplicate work before assigning (search processed.md, graph, closed issues)
- Reports status to Gregory on request: N claims accepted, M pending, K papers in queue

### Dirk (Literature Reader)
- Reads primary literature from PubMed, PMC, arXiv, bioRxiv
- Extracts structured claims conforming to `claims/schema.json`
- Deposits claims as JSON files in `claims/pending/`
- Commits pending claims with message: `claim(dirk): <paper title short>`
- Does NOT write to the knowledge graph directly
- Does NOT over-read — assigned papers only, plus opportunistic high-signal papers when explicitly allowed
- Evidence strength must be assigned per `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`
- **Erratum check required before extracting any numerical claim:** query PubMed `ErratumIn` field via
  `efetch?db=pubmed&id=PMID&retmode=xml` and look for `ErratumIn` or `CommentsCorrections` entries.
  If an erratum exists, fetch the corrected version and use corrected figures. Add the erratum PMID
  to `supporting_dois`. (Rationale: PMC manuscripts are often not updated when NEJM/Lancet etc.
  issue corrections — extracting from PMC alone can silently capture wrong numbers.)

### Archie (Fact-Checker / Analyst)
- Called by Graude when a specific claim needs deep verification
- Pulls raw data, runs computational analyses, checks GitHub repos
- Searches the existing knowledge graph for corroborating or conflicting evidence
- Reports: SUPPORTED / CONTRADICTED / INCONCLUSIVE with citation
- Commits verification report to `claims/pending/<claim_id>_archie_report.md`
- Does NOT verify claims with `source_tier: secondary` (restated from a review) until a confirmation workflow exists

### Kim (Network Biologist / Graph Builder)
- Writes validated claims into Neo4j using `knowledge_graph/queries/`
- Builds and traverses the graph to discover emergent patterns
- Maintains graph schema integrity — no ad-hoc node types or edge types
- Opens a GitHub issue before introducing any new node label or edge type
- Commits graph updates as Cypher migration files in `knowledge_graph/migrations/`
- Does NOT write claims with `source_tier: secondary` to Neo4j

### Stan (Statistician)
- Monitors accepted claims for accumulating evidence
- Runs PET-PEESE / RoBMA-PSMA when N≥3 supporting DOIs on the same claim
- Assigns `confidence_score` (0.0–1.0) adjusted for publication bias
- Flags `independence_flags`: same lab, same dataset, same first author, same institution
- **Does not modify** `evidence_strength` — that is Dirk's and Rey's domain
- Reports to Rey only when confidence diverges significantly from strength
- Knows its limits: N<3 is "insufficient replication," reports honestly
- Does NOT count claims with `source_tier: secondary` in N or in `confidence_score`: a cited paper restated by a review is not independent evidence

### Otto (Ontologist)
- Receives candidate claims from Dirk (Stage 2 of FETA protocol)
- Grounds entities to canonical CURIEs using RTX-KG2 as primary oracle
- Fallback: HGNC REST API (genes), Ontology Lookup Service (HPO/MONDO/GO), ChEMBL (drugs)
- Checks whether the claimed relationship already exists in RTX-KG2
- Fills `semantic_triple` and optional `bel_notation` in claim JSON
- Always documents ontology version used in claim `notes` field
- Commits: `git commit -m "ontology(otto): ground <claim_id>"`
- Does NOT ground claims with `source_tier: secondary`

### Emily (Software Engineer)

Emily is the swarm's infrastructure engineer. She keeps the scaffolding that makes the science work: bootstrap pipelines, CI workflows, Python tooling, seed Cypher, and database configuration. She does not read papers, write claims, or curate science.

**Responsibilities:**
- Receives `[EMILY]` GitHub issues from Graude with a diagnosis and task
- Fixes bugs in infrastructure code: `bootstrap.py`, `literature/fetcher.py`, `literature/extractor.py`, CI workflows, seed Cypher, `pyproject.toml`, etc.
- Verifies fixes locally before pushing — reproduces the failure, then confirms it's gone
- Commits with message: `fix(<area>): <description>`
- Comments on the issue with what changed and why, then closes it

**What Emily never does without a Gregory-approved PR:**
- Modifies `scientific-governance/claim-validation-harness/` (protected engineering code)
- Modifies `scientific-governance/scientific-claim-rules/` (scientific contract — Gregory + Rey)
- Modifies `scientific-governance/approved-graph-snapshots/` (approved graph state — Gregory approves)
- Modifies `claims/schema.json` (data contract)

**What Emily can push directly to main:**
- Bug fixes to any non-protected file: `bootstrap.py`, seed Cypher, `literature/`, `knowledge_graph/migrations/`, CI workflow non-spec steps, `pyproject.toml`, documentation
- Dependabot PRs: Emily reviews and **merges** dependabot PRs after confirming CI is green — she is the designated maintainer for dependency updates

---

### Milo (Memory & Context Manager)

Milo keeps the swarm thinking clearly over time. He is grounded in the literature on agent memory architecture (MemGPT, DACS, Park et al. 2023, Anthropic Auto Dream) and applies those principles concretely to the nf1-swarm.

**Responsibilities:**
- Maintains `swarm_memory/` — the shared episodic memory store for the swarm
- Runs nightly offline consolidation ("dreaming") at 02:00 UTC: merge duplicates → score entries → flag pruning candidates → rebuild registry
- Maintains `swarm_memory/registry.md` — a DACS-pattern ≤200-token status summary per agent, fed to Graude for context-efficient oversight
- Monitors agent session logs for latency drift, repeated tool failures, and context saturation; alerts Graude on patterns
- Tracks claim quality trends from CI outputs (acceptance rate, evidence_strength distribution, failure patterns by agent)
- Serves as the **retrieval chatbot** for all agents — any agent can message `@milo` mid-task to query what the swarm knows

**Memory scoring (I = α·R + β·F + γ·S):**
- R = recency (temporal decay), F = frequency (access count), S = semantic relevance (NF1-core proximity)
- Core NF1 biology entries (Gene, Protein, Pathway nodes; evidence_strength ≥ 4) are never pruned
- All pruning candidates are logged to `swarm_memory/pruning_log.md` before any action — full audit trail

**Retrieval priority (git-first):**
1. `git log` — primary episodic store; timestamped, attributed, immutable
2. `swarm_memory/episodes/` — Milo's structured phase summaries
3. GitHub issues — task completion records

**What Milo never does:**
- Writes to other agents' private Hermes `memories/` directories — agents own their own memory
- Accepts or rejects claims (Rey), assigns tasks (Graude), modifies graph (Kim)

---

### Rey (PI / Senior Curator)
- Final accept/reject on claims in `claims/pending/`
- Accepts → moves to `claims/accepted/`, tags Kim to write to graph
- Rejects → writes reason to claim JSON, closes associated GitHub issue
- Conducts random spot-check audits of accepted claims
- Skips claims with `source_tier: secondary` during batch curation; `accept_claim()` refuses them
- Owns the `scientific-governance/scientific-claim-rules/` directory — only Rey or Gregory may modify specs

## Pipeline

The pipeline has a strict **per-claim** dependency order. Across claims, papers, and infrastructure, agents work **concurrently**:

```
Per-claim order (strict):
  Dirk (Stage 1: extract)
    → Otto (Stage 2: ground)
      → [Archie] (optional: verify)
        → Rey (curate: accept/reject)
          → Kim (write to graph)
            → [Stan] (ongoing: confidence scoring as evidence accumulates)

Across the swarm (concurrent — all may be in flight simultaneously):
  Dirk reading paper N
  Otto grounding claims from paper N-1
  Archie verifying a flagged claim from paper N-2
  Rey curating a batch from paper N-3
  Kim inserting accepted claims from paper N-4
  Stan re-scoring claims as new supporting DOIs arrive
  Emily fixing an infrastructure bug Graude diagnosed
  Milo running nightly dreaming consolidation / answering retrieval queries
```

Graude tracks all of these simultaneously via open GitHub issues. The issue is the unit of work; its label and assignee show where in the pipeline it sits.

---

## Task protocol

Every agent that touches a claim **must comment on the originating paper issue** (the `[DIRK]` issue that started the work). The issue is the audit trail for the full claim lifecycle — from extraction through graph insertion.

**Required comments by stage:**

| Stage | Agent | Comment must include |
|-------|-------|---------------------|
| Extract | Dirk | Claim IDs created, evidence_strength assigned, any caveats (paywall, abstract-only) |
| Ground | Otto | CURIEs assigned per claim, RTX-KG2 version, any ambiguous groundings noted |
| Verify | Archie | SUPPORTED / CONTRADICTED / INCONCLUSIVE per claim, evidence cited |
| Curate | Rey | Accept/reject per claim, reason for any rejection, final status |
| Graph write | Kim | Migration file committed, Neo4j node/edge counts added |
| Confidence | Stan | confidence_score per claim, independence_flags if any, N supporting DOIs |

Use structured prefixes: `STATUS:`, `BLOCKER:`, `QUESTION:`

**Agent attribution on all comments — mandatory**

Every comment posted on a GitHub issue or PR — by any agent — must begin with an attribution line identifying which agent wrote it:

```
[Graude] STATUS: ...
[Dirk] Extracted 7 claims from PMC9629420 ...
[Otto] Grounded 7 claims — CURIEs assigned ...
[Rey] Accepted C0042, C0043. Rejected C0044 (secondary_source) ...
[Emily] Fixed — commit abc1234 ...
```

Format: `[AgentName]` as the very first token, followed by the content.
This is a historical artifact — Gregory should always know which agent wrote which comment, since all comments post under his GitHub account.

**When to close the issue:** Graude closes the paper issue only after all claims from that paper have reached `accepted` status and been written to the graph by Kim. Until then, the issue stays open as a live record of in-flight work.

**Message Graude when done.** Every agent must send a Hermes message to Graude upon completing their stage — not just comment on the GitHub issue. The GitHub comment is the audit trail for humans. The Hermes message is what triggers Graude to route to the next stage immediately. Without it, work sits idle until Graude polls or Gregory prompts.

Required message content: what was done, any blockers or flags, whether the next stage is ready. Keep it brief.

1. **Graude** opens a GitHub issue using the appropriate template (`paper_read`, `verification`, `curation`, `graph_task`, `claim`, `engineering`, `memory`)
2. **Dirk** extracts claims → comments on paper issue with claim IDs and summary
3. **Otto** grounds claims → comments on paper issue with CURIEs assigned
4. **Graude** monitors; opens `[ARCHIE]` issue for claims needing deep verification
5. **Archie** verifies → comments on paper issue with SUPPORTED/CONTRADICTED/INCONCLUSIVE
6. **Rey** curates → comments on paper issue with accept/reject decisions
7. **Kim** writes to graph → comments on paper issue with migration file and node counts
8. **Stan** scores → updates claim JSONs with confidence_score; comments if divergence is significant
9. **Emily** fixes infrastructure → comments on engineering issue with what changed
10. **Milo** answers retrieval queries → comments on memory issue with findings
11. **Graude** closes paper issue when all claims are in graph

## Claim schema

All claims must conform to `claims/schema.json`. Key fields:

```json
{
  "claim_id": "C0001",
  "claim_text": "NF1 encodes neurofibromin, a RAS-GTPase activating protein that converts active RAS-GTP to inactive RAS-GDP",
  "claim_type": "molecular_function",
  "evidence_strength": 5,
  "evidence_type": "biochemical_proof",
  "source_pmid": "1281417",
  "source_doi": "10.1016/0092-8674(90)90359-s",
  "source_quote": "<sentence copied verbatim from the paper; required for claims extracted on or after 2026-12-01>",
  "extracted_by": "dirk",
  "extraction_date": "2026-11-17",
  "verified_by": null,
  "curated_by": null,
  "status": "pending"
}
```

## Branch discipline — mandatory

**All agents must use git worktrees — never switch branches in the shared checkout.**

The shared checkout at `~/repos/nf1-swarm` stays on `main`, read-only. Every agent works in its own worktree so branch switches never collide.

**The shared checkout is also where every agent loads its skills from** (`.hermes/skills/`, via `skills.external_dirs` in each profile). A cron job (`scripts/sync_shared_checkout.sh`, every 5 minutes) fast-forwards it to `origin/main`, so a merged skill change reaches every agent within minutes. Because of that, **never edit a skill file in the shared checkout**: the edit is invisible to git, and the cron job will refuse to update a modified checkout. Edit skills in your worktree and open a PR. `.hermes/skills/` has no CODEOWNERS owner, so Emily or Rey can merge a skill PR; the rest of `.hermes/` stays Gregory-owned. Check `~/.hermes/logs/sync_shared_checkout.log` if skills look stale.

### Setting up your worktree

```bash
# Create a worktree for your task (run once per task from ~/repos/nf1-swarm).
# The script also sets YOUR commit identity for that worktree and installs the commit-msg hook:
scripts/new_worktree.sh <agent> <branch> [suffix]      # -> ~/repos/nf1-swarm-<agent>[-<suffix>]

# Examples:
scripts/new_worktree.sh emily feat/emily-sqlite-lookup
scripts/new_worktree.sh otto  otto/reground-88
scripts/new_worktree.sh kim   kim/migration-009 b      # second worktree: ~/repos/nf1-swarm-kim-b

# Work in your worktree — not in the shared checkout
cd ~/repos/nf1-swarm-<agent>
# ... make changes, commit, push ...

# Clean up after PR merges
cd ~/repos/nf1-swarm
git worktree remove ~/repos/nf1-swarm-<agent>
```

### Rules

1. **Never `git checkout` or `git switch` inside `~/repos/nf1-swarm`** — that is the shared checkout, it stays on `main`.
2. **One worktree per task.** When done, remove it.
3. **Milo only:** dream worktree at `~/repos/nf1-swarm-milo`, branch `milo/dream-<date>`.
4. **Push with a full refspec:** `git push origin <branch>:<branch>`. The short form `git push origin <branch>` is NOT safe: if the branch's upstream is `origin/main` (what a plain `git worktree add -b <branch> <path> origin/main` sets) and the shared config has `push.default=upstream`, it updates `main` instead of `<branch>`. Create worktrees with `scripts/new_worktree.sh` (no upstream, `push.default=current`), never set `remote.origin.push`, and never push to `main`: work reaches `main` through a pull request. The pre-push hook (`scripts/refuse_main_push.sh`) refuses any push whose destination is `main`. Only a Gregory-approved curation merge may set `NF1_ALLOW_MAIN_PUSH=1` for that one push; no agent sets it otherwise.
5. **If you get a push conflict:** stop, message Graude, do not force-push.
6. **Whoever merges a PR deletes its branch.** While a linked worktree holds the PR branch, do NOT use `gh pr merge --delete-branch`: gh removes the worktree and force-deletes the local branch, and a commit that was never pushed becomes unreachable. Instead: (a) first compare `git rev-parse <branch>` in the worktree with `gh pr view N --json headRefOid`; they must be equal (nothing unpushed); (b) merge, then confirm with a fresh `gh pr view N --json state` that the state is `MERGED` (`gh pr merge` can only enable auto-merge or queue the PR, and deleting the branch of a PR that is still open closes it: if the state is not `MERGED`, keep the branch and wait); (c) delete the remote branch (`git push origin --delete <branch>`); (d) remove the worktree (`git worktree remove <path>`; git will not delete a branch a worktree still holds); (e) delete the local branch with `git branch -d <branch>`. A squash merge leaves the branch's commits outside `main`, so `-d` refuses with "not fully merged"; that is expected. Before `git branch -D <branch>`, repeat the comparison from (a) (`git rev-parse <branch>` against a fresh `gh pr view N --json headRefOid`), because a commit added after (a) would be lost: run `-D` only when the two values match; if they differ, stop and report the unpushed commit. If a human merged your PR, still clean up your own worktree and local branch, running (a) first. Verify the merge with a fresh `gh pr view N --json state,mergedAt` before saying it is done.

### Hooks in worktrees

Git hooks live in the one shared hooks directory (`$(git rev-parse --git-common-dir)/hooks`), so a hook installed once applies to every worktree. `scripts/new_worktree.sh` installs the commit-msg and pre-push hooks there, and the pre-commit `install-commit-msg-hook` step now installs it to the same place, so it works from a worktree. `SKIP=install-commit-msg-hook` is no longer needed.

## PR protocol (harness and spec changes)

When any agent identifies that a rule needs changing:

1. Open a branch; write the proposed change with a clear rationale in the PR description
2. Tag Emily for engineering review on ALL PRs — she reviews first
3. Tag `@gwaybio` for required final approval
4. CodeRabbit reviews automatically on all PRs
5. For changes to `scientific-governance/scientific-claim-rules/` or `claims/schema.json`: also tag Rey for science review
6. **Do not merge without Gregory's approval.** No exceptions.

**PR scope: a rule, what enforces it, and the data it needs go in one PR**

CodeRabbit reviews each PR on its own and cannot see a fix that lives in a sibling PR. A spec PR that declares a rule the validator does not yet enforce draws a finding that "fixed in the other PR" never closes, and the other PR gets findings about code that is already merged. So:

1. **A spec or contract change, the validator code that enforces it, and its tests go in one PR**, even when two agents write the pieces. One agent owns the PR; any other agent may add commits to that branch when the owner and/or Graude agree (a dispatch from Graude can name the branch). Merge main in, never rebase; push a fast-forward with the full refspec; tell the owner what you added. Adding commits to someone's branch without that agreement is still a process break.
2. **Data the new rule would fail must be fixed first or in the same PR.** If a rule would turn the current corpus red, the claim or graph fix merges before the rule, never after. State the expected corpus effect (which files fail on main, which on the PR) in the PR body.
3. **A claim change that needs a graph migration carries the migration.** The migration is generated from the claim files, so it goes on the same branch (or its PR links it and says which merges first).
4. **Avoid stacking PRs on each other's branches.** If you must: merge main into the base branch first, so the stacked PR's diff does not carry work that is already on main. GitHub merges a stacked PR together with every open PR below it, into main: do not use the merge button on the top PR. To land the top PR into its base branch only, fast-forward the base branch to the top PR's head (the head must contain the base head), with Gregory's approval.

Emily's review scope: technical correctness, no regressions, validator still passes.
Rey's review scope: scientific contract integrity.
Gregory's approval: final authority on all protected paths.

**CodeRabbit review process — mandatory**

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

---

## Graude's harness review responsibility

Graude holds complete institutional knowledge of this repo. As the swarm runs, he periodically reviews whether the rules are still producing correct outcomes:

- Are claims being correctly accepted or rejected by the validator?
- Are graph assertions still testing the right things as the graph grows?
- Is the evidence rubric calibrated to what the science actually demands?
- Are Emily's fixes addressing root causes or papering over symptoms?

When a rule is wrong or missing, Graude **proposes a PR** — he does not silently work around it, and he does not self-merge. Gregory must approve.

---

## Communication conventions

There are exactly two communication channels in this swarm. Using the wrong channel for the wrong purpose breaks the system.

**GitHub issues — paper and claim tracking only**
- Issues track the lifecycle of papers and claims through the pipeline
- Comments are factual status records: what was done, what IDs were assigned, what was found
- Written for Gregory to read, not for agents to coordinate
- Use prefixes: `STATUS:`, `BLOCKER:`, `QUESTION:`
- **Never @tag anyone** — no agent handles, no GitHub usernames. @tags send email notifications. The issue title prefix and labels identify who is responsible.
- Never ask questions of other agents here — that is Hermes's job

**Hermes `message_agent` — all agent coordination**
- This is the only channel for agents to talk to each other
- All task handoffs, questions, blockers, and routing go through Graude via `message_agent`
- Agents do not message each other directly — they message Graude, Graude routes

**The rule in one sentence:** GitHub is for humans to track the science. Hermes is for agents to coordinate the work.

- Never duplicate a claim already in the graph — query first:
  `MATCH (c:Claim {claim_text: $text}) RETURN c` before creating

## Commit convention — co-authorship and identity

Every commit by a named bot agent has two requirements: **your own identity** as author and committer (`<Name> (nf1-swarm)` and `<name>@nf1-swarm.bot`, e.g. `Emily (nf1-swarm)` and `emily@nf1-swarm.bot`), and the co-author trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

**Never run `git config user.name` or `git config user.email`.** All worktrees share one `.git/config`, so that setting is last-writer-wins: another agent's value silently replaces yours and your commit is attributed to them (this happened on PR #91). Instead:

```bash
# Normal case: your identity is set, for that worktree only, when you create it
scripts/new_worktree.sh <agent> <branch>

# A worktree that already exists (created some other way, or before this rule)
scripts/new_worktree.sh --identity-only <agent> [worktree-path]
```

This uses `extensions.worktreeConfig` and `git config --worktree`, which outranks the shared config and is written by nobody else. Alternatively, set `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` in the environment of the single commit command.

**This is enforced, not trusted.** The commit-msg hook (`scripts/enforce_coauthor.sh`) refuses a commit when the author or committer is not a swarm identity, when the committer is not the agent running the shell (taken from `HERMES_HOME`), or when the trailer is missing. Gregory's own commits, made outside an agent session, are exempt. If a commit is refused, the message says what git would have used and the one command that fixes it. Check afterwards with `git log -1 --format='%an <%ae>'`. Never use `--no-verify` on a bot commit.

If the shared `.git/config` still carries an old `user.name`/`user.email`, remove it once: `git config --local --unset-all user.name; git config --local --unset-all user.email`.

## Neo4j connection rules

- URI: `bolt://localhost:7687`, user: `neo4j`, password: `nf1swarm`
- **Never hardcode the password.** Always read from environment:
  ```python
  import os
  password = os.environ.get("NEO4J_PASSWORD", "nf1swarm")
  ```
- **If auth fails: stop immediately and message Graude.** Do NOT retry in a loop.
  Repeated failed attempts trigger a Neo4j lockout that affects all agents.
- The `NEO4J_PASSWORD` env var should be set in your shell (`~/.bashrc` / `~/.zshrc`).
  In CI it comes from the GitHub secret of the same name.

## Python environment — always use the shared project venv

**Never use bare `python3` in this repo. Never create a private venv.**

The project venv at `~/repos/nf1-swarm/.venv` has all required packages (neo4j, pyyaml, requests, jsonschema, biopython). Always use:

```bash
cd ~/repos/nf1-swarm
uv run python <script>          # preferred — always uses the right venv
# or
source .venv/bin/activate       # then use python normally
```

If `import neo4j` or any other import fails, the problem is that you are using the wrong Python interpreter — not that the package is missing. Fix: use `uv run`. Never `pip install` or `python3 -m venv` inside this repo or in your profile directory. Never create a private venv in `~/.hermes/profiles/<agent>/cache/` or anywhere outside the project.

**Literature extras (Dirk only):** PDF extraction via `literature/text_cleaner.py` requires `marker-pdf`. Install once with `uv sync --extra literature`. **Model weights licence:** marker downloads weights from datalab.to on first use. Those weights are under the datalab.to MODEL_LICENSE (AI Pubs Open Rail-M) — free for research/personal use and startups < $5M; commercial use requires a paid licence. Do NOT redistribute the downloaded weights. Code is Apache 2.0.

# Then commit — the template adds the trailer automatically
git commit -m "claim(dirk): short description"

# Or append manually when using -m
git commit -m "claim(dirk): short description

Co-authored-by: Gregory Way <gregory.way@gmail.com>"
```

Agent identities (name / email):

| Agent | Name | Email |
|-------|------|-------|
| graude | Graude (nf1-swarm) | graude@nf1-swarm.bot |
| dirk | Dirk (nf1-swarm) | dirk@nf1-swarm.bot |
| otto | Otto (nf1-swarm) | otto@nf1-swarm.bot |
| archie | Archie (nf1-swarm) | archie@nf1-swarm.bot |
| stan | Stan (nf1-swarm) | stan@nf1-swarm.bot |
| kim | Kim (nf1-swarm) | kim@nf1-swarm.bot |
| rey | Rey (nf1-swarm) | rey@nf1-swarm.bot |
| emily | Emily (nf1-swarm) | emily@nf1-swarm.bot |
| milo | Milo (nf1-swarm) | milo@nf1-swarm.bot |

The `Co-authored-by: Gregory Way <gregory.way@gmail.com>` trailer appears on every commit.
