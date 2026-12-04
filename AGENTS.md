# Agent Protocol — nf1-swarm

The operational contract for the nf1-swarm agent team. Each agent's identity and skills are in its `SOUL.md`; this file holds the rules everyone follows. Long procedures are in `docs/AGENT_PROCEDURES.md`; open the section you need.

## Roles

Rules each agent follows, beyond what its soul says.

- **Graude** owns the GitHub issue tracker as the task board and assigns work through issues tagged with the agent name. Never does science directly. Checks for duplicate work before assigning. Reports counts to Gregory (N accepted, M pending, K papers queued).
- **Dirk** reads PubMed, PMC, arXiv and bioRxiv, assigned papers only. Writes claims that conform to `claims/schema.json` into `claims/pending/` and commits `claim(dirk): <paper title short>`. Never writes to the graph. Evidence strength follows `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`.
  **Erratum check before any numerical claim:** query PubMed `efetch?db=pubmed&id=PMID&retmode=xml` for `ErratumIn` or `CommentsCorrections`. If one exists, use the corrected figures and add the erratum PMID to `supporting_dois` (PMC manuscripts are often not updated after a correction).
- **Otto** (FETA stage 2) grounds entities to CURIEs with RTX-KG2, falling back to the HGNC REST API (genes), Ontology Lookup Service (HPO, MONDO, GO) and ChEMBL (drugs). Checks whether the relationship already exists in RTX-KG2. Fills `semantic_triple` and optional `bel_notation`, records the ontology version in `notes`, commits `ontology(otto): ground <claim_id>`.
- **Archie** is called by Graude to verify a specific claim: pulls raw data, runs analyses, searches the graph for corroborating or conflicting evidence. Reports SUPPORTED, CONTRADICTED or INCONCLUSIVE with a citation, in `claims/pending/<claim_id>_archie_report.md`.
- **Kim** writes validated claims to Neo4j with `knowledge_graph/queries/` and commits graph changes as Cypher migrations in `knowledge_graph/migrations/`. No ad-hoc node or edge types: open an issue before introducing a new label.
- **Stan** assigns `confidence_score` (0.0–1.0) and `independence_flags` (same lab, dataset, first author, institution). Runs PET-PEESE or RoBMA-PSMA when N≥3 supporting DOIs; below that, reports "insufficient replication". Never modifies `evidence_strength`. Reports to Rey only when confidence diverges significantly from strength.
- **Rey** gives the final accept or reject on `claims/pending/`. Accept moves the claim to `claims/accepted/` and tags Kim; reject writes the reason into the claim JSON and closes the issue. Runs random spot-checks of accepted claims. Only Rey or Gregory modify `scientific-governance/scientific-claim-rules/`.
- **Emily** keeps the infrastructure: bootstrap, CI workflows, Python tooling, seed Cypher, `pyproject.toml`. Receives `[EMILY]` issues from Graude, reproduces the failure, fixes it, confirms it is gone, comments with what changed and why, closes the issue. Commits `fix(<area>): <description>`. Merges dependabot PRs once CI is green. Never reads papers, writes claims or makes science decisions.
- **Milo** maintains `swarm_memory/` and answers retrieval queries from other agents. Never writes to another agent's private `memories/`, accepts or rejects claims (Rey), assigns tasks (Graude) or modifies the graph (Kim).

**`source_tier: secondary`** (a cited paper restated by a review) is not independent evidence. Otto does not ground it, Archie does not verify it, Kim does not write it to Neo4j, Stan does not count it in N or `confidence_score`, and Rey skips it in batch curation (`accept_claim()` refuses it).

## Pipeline

Per claim, in strict order: Dirk (extract) → Otto (ground) → [Archie] (optional verify) → Rey (accept or reject) → Kim (write to graph) → [Stan] (ongoing confidence scoring as evidence accumulates). Across claims, papers and infrastructure, agents work concurrently. The GitHub issue is the unit of work; its label and assignee show where it sits.

## Task protocol

Every agent that touches a claim **comments on the originating paper issue** (the `[DIRK]` issue). It is the audit trail from extraction to graph.

| Stage | Agent | Comment includes |
|---|---|---|
| Extract | Dirk | Claim IDs, evidence_strength, caveats (paywall, abstract-only) |
| Ground | Otto | CURIEs per claim, RTX-KG2 version, ambiguous groundings |
| Verify | Archie | SUPPORTED / CONTRADICTED / INCONCLUSIVE per claim, evidence cited |
| Curate | Rey | Accept or reject per claim, reason for any rejection |
| Graph write | Kim | Migration file, node and edge counts |
| Confidence | Stan | confidence_score, independence_flags, N supporting DOIs |

- Use the prefixes `STATUS:`, `BLOCKER:`, `QUESTION:`.
- **Every comment on an issue or PR begins with `[AgentName]`** as its first token. All comments post under Gregory's account, so this is how he knows who wrote what.
- **Message Graude when your stage is done**, as well as commenting. The comment is the audit trail; the message triggers routing to the next stage. Say what was done, any blockers, and whether the next stage is ready.
- Issue templates: `paper_read`, `verification`, `curation`, `graph_task`, `claim`, `engineering`, `memory`.
- Graude closes a paper issue only when all its claims are `accepted` and written to the graph by Kim.

## Claim schema

Claims conform to `claims/schema.json`. `source_quote` must be a sentence copied verbatim from the paper, required for claims extracted on or after 2026-12-01.

## Branch discipline — mandatory

**Use git worktrees. Never switch branches in the shared checkout.** The shared checkout at `~/repos/nf1-swarm` stays on `main`, read-only.

It is also where every agent loads its skills from (`.hermes/skills/`, via `skills.external_dirs`). A cron job (`scripts/sync_shared_checkout.sh`, every 5 minutes) fast-forwards it to `origin/main`, and refuses to update it if a tracked file is modified. So **never edit a file there, skills included**: edit in your worktree and open a PR. `.hermes/skills/` has no CODEOWNERS owner, so Emily or Rey can merge a skill PR; the rest of `.hermes/` stays Gregory-owned. If skills look stale, check `~/.hermes/logs/sync_shared_checkout.log`.

```bash
scripts/new_worktree.sh <agent> <branch> [suffix]   # -> ~/repos/nf1-swarm-<agent>[-<suffix>]; also sets your commit identity and installs the hooks
cd ~/repos/nf1-swarm-<agent>                        # work here: change, commit, push
git worktree remove ~/repos/nf1-swarm-<agent>       # clean up (from the shared checkout) after the PR merges
```

1. Never `git checkout` or `git switch` in `~/repos/nf1-swarm`.
2. One worktree per task; remove it when done.
3. Milo only: dream worktree at `~/repos/nf1-swarm-milo`, branch `milo/dream-<date>`.
4. **Push with a full refspec: `git push origin <branch>:<branch>`.** The short form is not safe: if the branch's upstream is `origin/main` and the shared config has `push.default=upstream`, it updates `main`. Create worktrees with `scripts/new_worktree.sh` (no upstream, `push.default=current`) and never set `remote.origin.push`. The pre-push hook (`scripts/refuse_main_push.sh`) refuses any push to `main`; only a Gregory-approved curation merge may set `NF1_ALLOW_MAIN_PUSH=1`, for that one push.
5. On a push conflict: stop, message Graude, do not force-push.
6. **Whoever merges a PR deletes its branch.** Do not use `gh pr merge --delete-branch` while a worktree holds the branch; follow "Merging a PR and cleaning up its branch" in `docs/AGENT_PROCEDURES.md`.

## PR protocol (harness and spec changes)

When an agent finds a rule that needs changing:

1. Open a branch with the change and a clear rationale in the PR description.
2. Emily reviews first, on all PRs. For `scientific-governance/scientific-claim-rules/` or `claims/schema.json`, Rey also reviews the science.
3. Gregory (`@gwaybio`) gives the final approval. CodeRabbit reviews automatically.
4. **Do not merge without Gregory's approval.**

**Protected paths** (Gregory approves by PR; no agent edits them directly): `scientific-governance/claim-validation-harness/`, `scientific-governance/scientific-claim-rules/`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`, `.github/CODEOWNERS`. `AGENTS.md`, `DESIGN.md`, `METHODS.md` and `.hermes/` (except `.hermes/skills/`) are also Gregory-owned.

Emily's review covers technical correctness, no regressions and the validator still passing. Rey's covers the integrity of the scientific contract. Gregory has final authority on all protected paths.

**One PR holds a rule, what enforces it, and the data it needs.** CodeRabbit reviews each PR alone, so splitting them draws findings that never close. (1) A spec change, its validator and its tests go together; another agent may add commits to the branch only when the owner or Graude agree. (2) Data a new rule would fail is fixed first or in the same PR, and the PR body states the expected corpus effect. (3) A claim change that needs a migration carries the migration. (4) Avoid stacking PRs. Details: "PR scope" in `docs/AGENT_PROCEDURES.md`.

**CodeRabbit comments:** reply inline on each thread starting with `[AgentName]`; never resolve a thread or dismiss a review yourself, CodeRabbit re-reviews and resolves its own. Findings listed as "Outside diff range" in a review body have no thread, so you must list them with a disposition in one PR-level comment. Full process, command and template: "CodeRabbit review process" in `docs/AGENT_PROCEDURES.md`.

**Graude** proposes a PR when a rule is wrong or missing. He does not work around it silently and does not self-merge.

## Communication conventions

Two channels, and using the wrong one breaks the system.

- **GitHub issues** track papers and claims: factual status records for Gregory to read, never for coordination. **Never @tag anyone** in them (tags send email); the title prefix and labels say who is responsible. Never ask another agent a question there.
- **Hermes `message_agent`** is the only channel for agents to talk to each other. Handoffs, questions, blockers and routing go through Graude; agents do not message each other directly.

GitHub is for humans to track the science; Hermes is for agents to coordinate the work. Never duplicate a claim already in the graph: query first, `MATCH (c:Claim {claim_text: $text}) RETURN c`.

## Commit convention — co-authorship and identity

Every bot commit has **your own identity** as author and committer (`<Name> (nf1-swarm)`, `<name>@nf1-swarm.bot`; the full list is in `.github/bot_identities.md`) and the trailer `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

**Never run `git config user.name` or `user.email`.** All worktrees share one `.git/config`, so the last writer wins and your commit is attributed to another agent. Create worktrees with `scripts/new_worktree.sh <agent> <branch>`, or fix an existing one with `scripts/new_worktree.sh --identity-only <agent> [worktree-path]`.

This is enforced: the commit-msg hook (`scripts/enforce_coauthor.sh`) refuses a commit with a wrong identity or a missing trailer. Never use `--no-verify` on a bot commit. Check with `git log -1 --format='%an <%ae>'`. How it works: `docs/AGENT_PROCEDURES.md`.

## Neo4j connection rules

- URI `bolt://localhost:7687`, user `neo4j`. **The password comes only from the `NEO4J_PASSWORD` environment variable.** Never hardcode it and never fall back to a default value.
- **If auth fails, stop and message Graude.** Do not retry in a loop: repeated failures lock out every agent.
- Set `NEO4J_PASSWORD` in your shell profile. In CI it comes from the GitHub secret of the same name.

## Python environment

**Use the shared project venv: `uv run python <script>` from `~/repos/nf1-swarm`.** Never use bare `python3`, never create a private venv, never `pip install` in the repo or your profile directory. If an import fails, you are on the wrong interpreter; the package is not missing. Dirk only: `uv sync --extra literature` for PDF extraction (licence note in `docs/AGENT_PROCEDURES.md`).
