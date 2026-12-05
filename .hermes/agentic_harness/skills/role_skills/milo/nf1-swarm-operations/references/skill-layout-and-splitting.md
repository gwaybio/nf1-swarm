# Skill layout and splitting a shared skill by role

Layout (README beside the skills): `.hermes/agentic_harness/skills/role_skills/<role>/<skill>/` (what a role
requires; agents read, a PR changes it) and `.../agent_skills/<agent>/<skill>/` (what the agent learned beyond
its role skill; the agent writes). Souls and profile files stay under `.hermes/profiles/`: they are written by
a human or a PR, while agent skills are written by the agent at runtime, so they need a live folder.

## Wiring a profile

- Agent skills: `hermes -p <a> config set skills.create_dir <agent-skills worktree>/.hermes/agentic_harness/skills/agent_skills/<a>`.
  Created and patched skills then land in git. The worktree is a long-lived branch off the PR/main branch;
  fast-forward it after merges so it does not diverge. Delete the profile's old local copy afterwards.
- Role skills: every profile lists the whole `role_skills/` folder of the shared checkout in `skills.external_dirs` (set the list in one
  `config set`), so any agent can read any role skill. A new role skill needs no config change. `config set` of a list can land the new lines outside their block while the file still
  parses, so load the YAML afterwards (`uv run --with pyyaml`) and print `skills.external_dirs` and `create_dir`
  for every profile.
- Verify by calling `skills_list` and `skill_view` for the skill under that profile (see the testing section
  in `context-refresh-and-curator.md`), not by reading config.
- Each soul gets one rule naming its role skill and when to load it; the shared skill is retired in the same PR
  and every doc that names its path is updated (grep the old path).

## Splitting

1. Read the whole shared skill and every reference with line numbers; assign each section and pitfall to the
   role that acts on it. Rey-only and Archie-only material goes with them.
2. Script the split instead of retyping: pull pitfall lines by number so the wording is carried over
   verbatim, strip the old numbering, and write one SKILL.md per role plus the references that role needs
   (a reference used by two roles is copied to both).
3. Drop what AGENTS.md already says (worktree, identity, push refspec, tagging, shared-checkout and governance
   rules) and anything obsolete (retired prerequisites, legacy ID paths); the role skill points to AGENTS.md.
4. Scrub credentials and stale cross-references ("AGENTS.md rule N", documented default passwords): the
   password comes from the environment only.
5. Grep the result for tags, `rule N`, `protected`, retired tool names; run the tests; check each skill loads.
6. Tell the owners to skim their carried-over pitfalls; the split does not re-verify them.
