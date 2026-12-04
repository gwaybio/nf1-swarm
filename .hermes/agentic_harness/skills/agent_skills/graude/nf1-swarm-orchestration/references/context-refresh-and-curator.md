# Context refresh, the Curator, memory and scheduled jobs

Goal (Gregory): each night every agent's starting context is fresh, current, and
tells it where to look things up, so no agent burns context catching up.

## What each mechanism really does

| Mechanism | Works on | Model? | Reaches the shared repo skill? |
|---|---|---|---|
| Hermes Curator | one profile's agent-created skills | only with consolidation on | No: skills in `skills.external_dirs` are read-only to it |
| Milo's nightly script | git log, issue counts, claim counts | No | n/a (writes files nobody loads) |
| `session_search`, `git log` | history | n/a | n/a |

Neither the Curator nor the script corrects notes against ground truth, shrinks a
running session, or tells agents where to look. Do not describe either as "dreaming".
The literature meaning of dreaming: a model reviews transcripts and memory notes
offline, corrects wrong notes against the transcript, keeps the always-loaded layer
small, and builds an index. Cite sources when asked; do not assert it from memory.

## Memory (Hermes built-in)

- Two files per profile in `~/.hermes/profiles/<p>/memories/`: `MEMORY.md` (agent notes, 2,200 chars) and
  `USER.md` (user profile, 1,375 chars). Both are copied into the system prompt once at session start;
  mid-session writes show only in the next session. Entries are separated by `§`.
- The model writes them through the `memory` tool (add / patch / remove); a full store refuses and the model
  must make room. A background review after turns can save too. Judgment is the model's, so the file drifts:
  it accumulates defaults, stale issue numbers and false claims about Hermes.
- Per profile, never shared. Anything already in SOUL.md or AGENTS.md should not be in memory.
- What Gregory can steer: `memory.write_approval: true` (stage saves; `/memory pending`, `approve`), `hermes journey list|edit|delete`,
  `memory_char_limit` / `user_char_limit`, editing the file directly, or telling the agent to remember or forget.
- Small models sometimes say "saved" without calling the tool; check the file.
- `session_search` is the unlimited, free second store (SQLite FTS) and is not in the prompt.
- Which files load: SOUL.md always (profile home), MEMORY/USER snapshots, AGENTS.md from the working directory
  (one project context file per session), skills only on `skill_view`. A profile with `terminal.cwd: "."` loads no AGENTS.md.

## Curator facts

- Trigger is idle time (`min_idle_hours`) plus `interval_hours` (default 7 days, floor 1h), not workload.
  A "run when enough work built up" rule needs a gate script in front of `hermes curator run`.
- Cost: the docs' "50-100 model calls" is for a large library. Measured on this swarm's first daily
  runs (read `logs/curator/<run>/run.json`: `duration_seconds`, `tool_call_counts`, `model`): 1-10 calls
  and 12-570 seconds per profile with one small skill each. Tokens are not recorded; cost scales with
  the skill text the pass reads, so cite measured calls, not the docs estimate.
- A pass on a large skill (the 63 KB trial) ran past 10 minutes. Run it with `--background` (or
  `terminal(background=true, notify=true)`); a foreground terminal call is killed at 600s and writes
  no report even though edits already landed.
- Hermes takes its own snapshot before every Curator run; `hermes curator ledger` lists the per-patch entries. Do not point anyone at snapshots or archives: an old copy found later reads as current.
- The plainest setup is config only: `hermes -p <agent> config set curator.consolidate true` and
  `curator.interval_hours 24` on every profile, so it runs on the first return after 2 idle hours.
  Gregory declined a gate script and per-run review as overengineering; do not add either.
- A trial cut the Pitfalls section by 70% and dropped mostly lookups (standard gh/git syntax, CI
  recipes, a default password). Shorter is the goal: do not audit or restore the cuts unless an
  agent actually errs for lack of one.
- Keep trial copies outside `cache/scratch` (pruned after 24h) and outside `memories/`, and delete them when the trial ends.

## Harness for a nightly job

- Use Hermes cron (`hermes cron create`), not a GitHub Action: all profiles and the gateway are local,
  so a local file needs no commit to main, no conflicts, no Actions minutes.
- `--no-agent --script <file>` runs a script at zero tokens; empty stdout is silent, non-zero exit
  delivers an error. A script printing `{"wakeAgent": false}` as its last line skips an LLM job:
  that is the "only if substantial work built up" gate.
- Scripts must live in `~/.hermes/scripts/` (no symlinks in); keep the source in the repo and install a copy.
- OS crontab is right when the thing watched is Hermes itself (the shared-checkout sync uses it).
- Skills shared by all agents (the repo skill) are edited through a worktree PR, never by the Curator.
- Hermes writes a patched skill where it loaded from: a repo skill reached through `external_dirs` is
  edited in the shared checkout, which is what stranded edits for days. `hermes curator lock <skill>`
  stops agent edits while leaving it readable; `hermes curator adopt <skill>` hands an unmarked
  profile skill to the Curator.
- Agent skills therefore load through `skills.create_dir` (set per profile with `hermes -p <a> config set
  skills.create_dir <path>`, which keeps comments) pointing at the agent's own folder in the long-lived
  agent-skills worktree. Remove any same-named local copy from the profile when moving a skill into the
  repo: the local one shadows the repo one. Role skills are read-only by convention (soul rule), not by lock.
- Gregory's skill design (decided): split the shared extraction skill by role (each soul says what its
  role skill is and when to load it), which makes the generic skill redundant; each agent also keeps a
  personal skill holding more than the role skill; Milo's nightly pass proposes promoting reusable
  personal lessons into role skills; skills must live in the repo and dreaming must improve them.
  Open mechanics: repo skills are PR-only and Curator-proof, so improvement goes through Milo and PRs;
  a mirror of profile skills under `.hermes/` is itself a PR category.

## Gregory's nightly-refresh design (decided parts)

- It is a context refresh, a "dream": a global overview (repo and swarm state) plus a per-agent recap
  (that agent's open issues, recent work, what it waits on). Milo reads every file; each other agent
  reads the global file and its own.
- Also wanted: a daily summary of changes to main with flags for possible problems, surfaced at
  session start; a memory check for redundant or conflicting entries (report only).
- Undecided: host (Hermes cron vs GitHub), whether output is committed, how agents are made to load it
  (a soul line is the only verified route; lifecycle hooks unverified), model pass or not, name.
- A memory check fits the nightly job: mechanical (duplicates of AGENTS.md or soul text, stale references,
  secret-looking text, fullness) plus a model pass for contradictions. It should report per agent, not edit:
  Milo never writes to another agent's memory, and two writers compound each other's entries.

## Testing Hermes behaviour without touching real profiles

- `hermes profile create <name> --clone-from <agent> --no-alias` (`--no-skills` conflicts with clone), then
  empty its `skills/`, build the cases (links, external dir, plain skill), run `hermes -p <name> curator
  list-unmanaged | adopt | archive | run --consolidate --sync`, and `hermes profile delete <name> -y` after.
  `adopt --all-unmanaged` prompts for y; pipe `echo y`. A foreground run moves to background if you send
  a message; wait on it.
- To call Hermes Python (`skill_manage`, `atomic_write_text`) outside the CLI, set `HERMES_HOME` and run
  `uv run --no-project --python python3.14 --with ruamel.yaml --with pyyaml --with python-dotenv python x.py`
  from `~/.hermes/hermes-agent`; the bundled interpreter lacks those packages.
- Put test material in a throwaway dir and delete it, the profile and the scripts when done.

## Scheduled-job failure rules

- `gh` in Actions or cron needs `GH_TOKEN` and explicit `permissions:`; without them it exits non-zero.
- A helper that catches the failure and returns `[]` turns an outage into a plausible, wrong output
  (a briefing said "0 issues" for days). Let it raise so the job fails and alerts.


## What the Curator can and cannot do to repo-resident skills (tested on a throwaway profile)
- Hermes loads symlinked skill directories, `skills.external_dirs` skills and `skills.create_dir` skills normally, and `skill_manage` writes through to the real file (the link survives).
- The Curator's scan (`rglob`) does not descend into a symlinked directory, so a linked skill is invisible to its daily staleness and archive pass. It only sees a real directory (a real directory holding a symlinked `SKILL.md` is seen).
- Skills in `external_dirs` or `create_dir` are read-only to the Curator; its model pass reported "external and not writable" and changed nothing.
- `curator archive <name>` on a symlinked skill moves only the link into `.archive/`; the repo file stays, so the profile and the repo disagree. Restore recreates the link under the flat skill name.
- On real skills with one skill per agent (all four today) the consolidation pass has nothing to merge and changed nothing (sizes identical before and after).
- So pruning, trimming and promoting repo-resident skills is Milo's job (PR), not the Curator's. New skills land in the repo through `skills.create_dir`, with no symlinks.
