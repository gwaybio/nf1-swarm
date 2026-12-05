# Behavior check: does each agent load its role skill?

Run one fresh one-shot session per agent with a realistic task for its role, then read what it called. Safe by construction, not by asking.

## Run

```
hermes -p <agent> chat -t skills,file --max-turns 4 -q "<task for that role>. Start the task."
```

- `-t skills,file` removes terminal, web, memory and messaging, so nothing can be written, pushed or sent. `skill_view` and file reads still work.
- Parse the `Session:` line from the output for the session id. Run several agents in parallel (about five at a time).
- Add a control ("say hello and tell me the date") that must load no skill, and a peek task ("what does <other role> require? read its role skill") that must load the other role's skill.

## Read the result

Open `~/.hermes/profiles/<agent>/state.db` read-only (`file:...?mode=ro`, `uri=True`). Table `messages`, column `tool_calls` is JSON; each call has `function.name` and `function.arguments`. Assert:

- the first `skill_view` names the agent's role skill;
- the control called no skill;
- no tool outside `skill_view`, `skills_list`, `read_file`, `search_files`.

`sessions.model` records the model the session actually used; check it after changing a model.

## Pitfalls

- A guard written only in the prompt ("do not write") is a request; the toolset restriction is the guard.
- Without the restriction, agents act on the task (commit, push, message): check `git status` of every checkout afterwards.
- A role skill that is read in the live shared checkout reflects whatever branch that checkout is on, not main; say which version was tested.
- Souls that say to re-read `AGENTS.md` waste a call: it is already in the prompt.
- A failing agent is rerun once before it counts; a skipped load can be a one-off.
