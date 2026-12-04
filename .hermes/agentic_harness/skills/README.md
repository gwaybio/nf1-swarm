# Skills

Every skill an agent loads lives here, in git, as one live copy. One folder per skill with a `SKILL.md` (and optional `references/`).

```
.hermes/agentic_harness/skills/
  role_skills/<role>/<skill>/     what the role requires; loaded read-only; changes by PR
  agent_skills/<agent>/<skill>/   what that agent learned beyond its role skill; the agent writes here
```

- **Role skills** are not populated yet. They come from splitting `.hermes/skills/nf1-claim-extraction` by role (Dirk extraction, Rey curation, Otto grounding, and so on); that skill is retired once the split is done.
- **Agent skills** are written by the agent. Each profile sets `skills.create_dir` to its own `agent_skills/<agent>/` folder in the `nf1-swarm-agent-skills` worktree, so a skill the agent creates or patches lands in the repo and reaches main through a PR. The five agents without a skill yet (Dirk, Otto, Archie, Stan, Rey) get their folder when they create one.
- The Hermes Curator does not see or edit these skills (tested): they are pruned, trimmed and promoted into role skills by PR.
- The paths are expected to move in the repository refactor (#174); keep references to them in one place.
