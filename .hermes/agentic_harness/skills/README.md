# Skills

Every skill an agent loads lives here, in git, as one live copy. One folder per skill with a `SKILL.md` (and optional `references/`).

```
.hermes/agentic_harness/skills/
  role_skills/<agent>/<skill>/    what the role requires; read-only for the agent; changed by PR
  agent_skills/<agent>/<skill>/   what that agent learned beyond its role skill; the agent writes here
```

- **Role skills.** Every agent has one, named in its `SOUL.md` ("Your role skill is ..."): Dirk `nf1-extract-claims`, Otto `nf1-ground-claims`, Rey `nf1-curate-claims`, Archie `nf1-verify-claims`, Stan `nf1-score-confidence`, Kim `nf1-graph-migrations`, Emily `git-commit-and-ci-editing`, Milo `nf1-swarm-operations`, Graude `nf1-swarm-orchestration`. Each profile loads only its own folder through `skills.external_dirs`, pointing at the shared checkout. The former per-agent guides (Dirk, Otto, Kim, Emily, Stan) are folded in as references or into the skill; there is no second copy. They were moved with their content, not yet trimmed: Kim's, Emily's, Milo's and Graude's skills still repeat things `AGENTS.md` says, and Milo's describes the old dream. Each is trimmed when we reach that soul.
- **Agent skills** are written by the agent. Each profile sets `skills.create_dir` to its own `agent_skills/<agent>/` folder in the `nf1-swarm-agent-skills` worktree, so a skill the agent creates or patches lands in the repo and reaches main through a PR. The folders start empty.
- **Role skills are locked** in every profile (`hermes -p <agent> curator lock <skill>`): Hermes refuses an agent's write to them, so an agent cannot dirty the shared checkout. The lock lives in the profile's `skills/.usage.json`, outside git; `scripts/check_profiles.py` reports a role skill that is not locked.
- The Hermes Curator does not see or edit these skills (tested): they are pruned, trimmed and promoted into role skills by PR.
- The paths are expected to move in the repository refactor (#174); keep references to them in one place.
