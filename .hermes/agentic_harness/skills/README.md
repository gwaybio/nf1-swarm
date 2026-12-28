# Skills

Every skill an agent loads lives here, in git, as one live copy.
One folder per skill with a `SKILL.md` (and optional `references/`).

```
.hermes/agentic_harness/skills/
  role_skills/<agent>/<skill>/    what the role requires; read-only for the agent; changed by PR
  agent_skills/<agent>/<skill>/   what that agent learned beyond its role skill; the agent writes here
```

- **Role skills.**
  Every agent has one, named in its `SOUL.md` ("Your role skill is ..."): Dirk `nf1-extract-claims`, Otto `nf1-ground-claims` (and `nf1-curate-questions` for Question QC), Rey `nf1-curate-claims`, Archie `nf1-verify-claims`, Stan `nf1-assess-evidence`, Agnes `nf1-curate-assertions`, Kim `nf1-graph-migrations`, Emily `git-commit-and-ci-editing`, Milo `nf1-swarm-operations`, Graude `nf1-swarm-orchestration`.
  Every profile lists the whole `role_skills/` folder of the shared checkout in `skills.external_dirs`, so any agent can read any role skill; its own is the one it loads first.
  The former per-agent guides (Dirk, Otto, Kim, Emily, Stan) are folded in as references or into the skill; there is no second copy.
  Each skill holds what only that role needs; the shared rules stay in `AGENTS.md`.
- **Agent skills** are written by the agent.
  Each profile sets `skills.create_dir` to its own `agent_skills/<agent>/` folder in the `nf1-swarm-agent-skills` worktree, so a skill the agent creates or patches lands in the repo and reaches main through a PR.
  The folders start empty.
- **Role skills are locked** in every profile (`hermes -p <agent> curator lock <skill>`): Hermes refuses an agent's write to them, so an agent cannot dirty the shared checkout.
  The lock lives in the profile's `skills/.usage.json`, outside git; `scripts/check_profiles.py` reports a role skill that is not locked.
- The Hermes Curator does not see or edit these skills (tested): they are pruned, trimmed and promoted into role skills by PR.
- The paths are expected to move in the repository refactor (#174); keep references to them in one place.
