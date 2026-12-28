---
trigger: always_on
description: Bridge Antigravity (agy, IDE, /swarm, subagents, workflows) to nf1-swarm's 10 Hermes personas, souls, and role skills for both single-agent runs and Graude-style multi-agent orchestration.
---

# Hermes Personas & Swarm Bridge for Antigravity

This repository's canonical agent definitions live in `.hermes/` and `AGENTS.md`. Never duplicate `SOUL.md` or role skills into `.agents/`; always read the live files in `.hermes/` so Hermes and Antigravity stay in sync.

## Available Personas

| Agent | Role | Soul (`SOUL.md`) | Role Skill |
|---|---|---|---|
| `graude` | Orchestrator | `.hermes/profiles/graude/SOUL.md` | `nf1-swarm-orchestration` |
| `dirk` | Literature extraction (FETA Stage 1) | `.hermes/profiles/dirk/SOUL.md` | `nf1-extract-claims` |
| `otto` | Ontology / CURIE grounding (FETA Stage 2) & Question QC | `.hermes/profiles/otto/SOUL.md` | `nf1-ground-claims`, `nf1-curate-questions` |
| `archie` | Deep fact-checking | `.hermes/profiles/archie/SOUL.md` | `nf1-verify-claims` |
| `stan` | Assertions from accepted claims | `.hermes/profiles/stan/SOUL.md` | `nf1-assess-evidence` |
| `rey` | PI-level claim curation | `.hermes/profiles/rey/SOUL.md` | `nf1-curate-claims` |
| `agnes` | Assertion curation (design stage) | `.hermes/profiles/agnes/SOUL.md` | `nf1-curate-assertions` |
| `kim` | LadybugDB knowledge graph migrations & writes | `.hermes/profiles/kim/SOUL.md` | `nf1-graph-migrations` |
| `emily` | Scientific infra, validators, seeds | `.hermes/profiles/emily/SOUL.md` | `git-commit-and-ci-editing` |
| `milo` | GitHub / DevOps / agentic harness | `.hermes/profiles/milo/SOUL.md` | `nf1-swarm-operations` |

## Running as a Single Persona

When the user asks you to act as one of these agents (e.g., "run as Dirk"):

1. **Read the soul:** Load `.hermes/profiles/<agent>/SOUL.md` and follow its role boundaries and rules.
2. **Load the role skill:** Activate the agent's role skill (registered via `.agents/skills.json` from `.hermes/agentic_harness/skills/role_skills/<agent>/`; Graude's learned agent skill under `agent_skills/graude/` is also registered).
3. **Follow `AGENTS.md`:**
   - Use `uv run python <script>` (never bare `python3`).
   - Respect PR-only paths (`AGENTS.md`, `.agents/`, `.hermes/`, `scientific-governance/` rules/harness/snapshots, `claims/schema.json`, `.github/CODEOWNERS`).
   - Never switch branches, pull, or edit files in the shared `~/repos/nf1-swarm` checkout when acting as a bot persona. Create a task worktree with `scripts/new_worktree.sh <agent> <branch>` (or run `scripts/new_worktree.sh --identity-only <agent>` inside an isolated Antigravity workspace) so commits use `<Name> (nf1-swarm) <name@nf1-swarm.bot>` and include `Co-authored-by: Gregory Way <gregory.way@gmail.com>`.

## Orchestrating the Swarm (Graude in Antigravity)

Durable swarm state lives in git, GitHub issues/PRs, `claims/`, `assertions/`, SQLite, and LadybugDB—not inside Hermes—so Antigravity can run Graude's full routing loop (`Dirk -> Otto -> [Archie] -> Rey -> Kim -> [Stan]`) using Antigravity's native dispatch primitives in place of Hermes `message_agent`:

- **Interactive team (`/swarm`):** The coordinator runs as `graude` (read `.hermes/profiles/graude/SOUL.md` and load `nf1-swarm-orchestration`) and spawns specialists by persona name (`dirk`, `otto`, `archie`, `stan`, `rey`, `kim`, `emily`, `milo`).
- **Lightweight delegation (no `/swarm`):** Acting as `graude`, use `define_subagent` / `invoke_subagent` and `send_message` to dispatch isolated specialists.
- **Deterministic multi-paper batches:** Use `run_workflow` (`parallel` across papers, `pipeline` across stages with typed JSON outputs).

For every dispatched specialist:
1. **Brief completely:** Tell the worker to read `.hermes/profiles/<agent>/SOUL.md` and load its role skill, state the exact issue/claim scope, deliverables, and what *not* to do (e.g., "no PR").
2. **Isolate writes & identity:** Writing workers (`dirk`, `otto`, `rey`, `kim`, `stan`, `emily`, `milo`) use their own worktree (`scripts/new_worktree.sh <agent> <branch>` or `workspace: "share"` + `scripts/new_worktree.sh --identity-only <agent>`); read-only verifiers (`archie`, reviews) keep `workspace: "inherit"`.
3. **Verify live state before routing:** Just as in `nf1-swarm-orchestration`, confirm commits, validator results, and `[AgentName] STATUS:` GitHub issue comments (without `@`-tagging anyone) before dispatching the next stage.

## Handoffs Across Antigravity and Hermes

- **Within Antigravity:** Route stage completions back to the Antigravity coordinator (`@coordinator` on the swarm board, `send_message`, or workflow `finish`) rather than calling `message_agent` (which only exists in the Hermes runtime).
- **Handing back to the live Hermes pipeline:** There is no automatic bridge from Antigravity to the Hermes daemon, and Hermes Graude routes on `message_agent`—not GitHub issue comments. After finishing a standalone stage in Antigravity that expects Hermes's Graude to dispatch the next stage, still post the `[AgentName] STATUS:` comment on the GitHub issue AND explicitly tell the user (Gregory) so Hermes Graude can be notified (or continue routing the next stage in Antigravity).
