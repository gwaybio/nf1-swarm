# Hermes Profile Management for nf1-swarm

## Safe files to track in git (per agent)

| File | Safe? | Notes |
|------|-------|-------|
| `SOUL.md` | Yes | Pure text identity, no secrets |
| `profile.yaml` | Yes | Display name, shape, description |
| `gitconfig` | Yes | name + email + commit.template only |
| `config.yaml` | Never | May contain API keys / provider tokens |
| `state.db*` | Never | Session state |
| `auth.lock`, `gateway.lock` | Never | Auth state |
| `memories/`, `sessions/`, `cache/` | Never | Runtime data |
| `logs/`, `pairing/`, `platforms/` | Never | May contain device tokens |
| `plugins/`, `plugin-update-checks/` | Never | Extension state |

The `.gitignore` in `nf1-swarm` already blocks all runtime data via
`.hermes/profiles/*/config.yaml` and similar patterns.

## Secret scan before staging

```bash
grep -riE "(sk-|api.key|token|password|secret)" .hermes/profiles/<name>/
```

If this produces any output, do not stage those files.

## Creating a new agent profile: checklist

1. `mkdir -p /home/gway/.hermes/profiles/<name>`
2. Copy `config.yaml` from an existing profile as a base (stays local, never committed).
3. **Patch the model block** — find the `model:` section and set:
   ```yaml
   model:
     default: claude-sonnet-4-6
     provider: anthropic
     base_url: https://api.anthropic.com
   ```
   The template has BOTH a second `provider:` key at line ~113 AND a second `base_url:` key at line ~117. Comment out or replace BOTH — having duplicates causes the YAML parser to log a warning on every call, the terminal tool to silently break, and the gateway to skip the profile entirely with 'Skipping broken secondary profile'. Verify before saving:
   ```bash
   grep -n "^  provider:\|^  base_url:" config.yaml
   # Must show exactly one of each — both in the model: block
   ```
4. Write `SOUL.md` — role, mission, orientation, what requires a PR vs. direct push.
5. Write `profile.yaml` — description (60 chars max), shape (`blobatar::*`), title.
6. Write `gitconfig` with `[user]` name/email **and** `[commit] template`:
   ```ini
   [user]
       name = Agentname (nf1-swarm)
       email = agentname@nf1-swarm.bot

   [commit]
       template = ~/repos/nf1-swarm/.github/commit_template.txt
   ```
7. Copy the three safe files into `~/repos/nf1-swarm/.hermes/profiles/<name>/`.
8. Run the secret scan above before staging.
9. The profile must be loaded by the Hermes daemon before `message_agent` can reach the agent.
10. Keep AGENTS.md, `.hermes/context.md` team table, and `bot_identities.md` consistent with every new agent.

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
