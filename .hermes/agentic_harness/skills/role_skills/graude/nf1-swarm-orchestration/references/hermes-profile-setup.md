# Hermes Profile Management for nf1-swarm

## What is tracked and how the live profile links to it

Every non-secret profile file is tracked in `.hermes/profiles/<agent>/` and the live file in `~/.hermes/profiles/<agent>/` is a symlink to it:

| File | Live link points to | Why |
|------|---------------------|-----|
| `SOUL.md`, `gitconfig` | the shared checkout | written by a human or a PR, read-only for agents |
| `config.yaml`, `profile.yaml` | the agent-skills worktree | Hermes writes them (`config set`, UI); the nightly PR carries the change to main |

Never tracked: `.env` (keys), `auth.lock`, `state.db*`, `memories/`, `sessions/`, `cache/`, `logs/`, `pairing/`, `platforms/`, `plugins/`. `config.yaml` holds only settings that differ from Hermes defaults (Hermes merges defaults under it) and no secrets; `tests/code/test_profiles_tracked.py` fails on a secret-looking value, and `scripts/check_profiles.py` (no argument) reports any live file that is not the right link, a wrong `GIT_CONFIG_GLOBAL`, or a dead `external_dirs` entry.

## Creating a new agent profile: checklist

1. `hermes profile create <name>` (or `mkdir` the profile), then write the four files in the repo under `.hermes/profiles/<name>/`: `SOUL.md`, `profile.yaml`, `gitconfig` (`[user]` name `Name (nf1-swarm)` and email `name@nf1-swarm.bot`, plus `[commit] template = ~/repos/nf1-swarm/.github/commit_template.txt`), and a minimal `config.yaml` with `model` (`default`, `provider`, `base_url` together), `terminal.cwd: /home/gway/repos/nf1-swarm`, `skills.create_dir` ending `.hermes/agentic_harness/skills/agent_skills/<name>`, `curator` settings. Add the name to `AGENTS` in `scripts/check_profiles.py`.
2. Link the live files: `SOUL.md` and `gitconfig` to the shared checkout, `config.yaml` and `profile.yaml` to the agent-skills worktree; set `GIT_CONFIG_GLOBAL=<profile>/gitconfig` in the profile's `.env`.
3. Run `uv run python scripts/check_profiles.py` (must print "agree") and the tests.
4. The profile must be loaded by the Hermes daemon before `message_agent` can reach the agent. A wrong model is the usual cause of "never answered: the request was cancelled".
5. Keep AGENTS.md, the `.hermes/context.md` team table and the docs diagram consistent with every new agent.

## First-message troubleshooting

- **"No teammate named X"** — profile directory doesn't exist or daemon hasn't loaded it yet. Check `ls /home/gway/.hermes/profiles/<name>/` and that the profile files are in place.
- **"Never answered: the request was cancelled"** — almost always a wrong or unavailable model. The agent launched, hit the API, and timed out. Fix `config.yaml` model block and resend. Confirm the fix worked by checking `agent.log`: `grep "model=" /home/gway/.hermes/profiles/<name>/logs/agent.log | tail -3`.

## profile.yaml shape reference

```yaml
description: One sentence. 60 chars max.
description_auto: false
ui_meta:
  hermes-bots:
    shape: blobatar::gear   # gear, droplet, hexagon, etc.
    imageKind: shape
    title: Short display title
    created: <unix_ms>
_ui_meta_revisions:
  hermes-bots: 1
```

## Commit template and enforcement hook

All bot gitconfigs point to `~/repos/nf1-swarm/.github/commit_template.txt`.
That file contains the co-author trailer for Gregory.
When committing with `-m`, append manually:
```
Co-authored-by: Gregory Way <gregory.way@gmail.com>
```

A commit-msg hook (`scripts/enforce_coauthor.sh`) blocks bot commits missing the trailer. It is auto-reinstalled by pre-commit on every run. After a fresh clone or when the hook is missing:
```bash
uv run pre-commit install
# or manually:
cp scripts/enforce_coauthor.sh .git/hooks/commit-msg && chmod +x .git/hooks/commit-msg
```

The hook exempts `gregory.way@gmail.com` (human commits). All other committer emails are checked. A commit appearing under the wrong bot identity means an agent ran `git commit` before setting their identity with `git config user.name/email` — the hook saw the last-set identity and allowed it. Always verify identity before committing:
```bash
git config user.email   # must match agentname@nf1-swarm.bot
```
