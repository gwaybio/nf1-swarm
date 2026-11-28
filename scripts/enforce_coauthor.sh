#!/usr/bin/env bash
# commit-msg hook: attribution check for the nf1-swarm bots.
# Installed ONCE into the shared hooks dir ($(git rev-parse --git-common-dir)/hooks/commit-msg),
# which every worktree uses, by scripts/new_worktree.sh. Source of truth: this file.
#
# Why this exists: every agent shares one machine and one repository, so a `git config user.name`
# in the shared .git/config is overwritten by whoever ran it last, and commits get the wrong
# author (PR #91). Identity is now set per worktree (scripts/new_worktree.sh) and this hook
# refuses any commit whose identity is wrong, so a forgotten or stale setting cannot reach history.
#
# Checks, in order:
#   1. author and committer resolve (git var reads env vars, -c flags and every config scope,
#      unlike `git config user.email` which ignores GIT_AUTHOR_* variables)
#   2. both look like a swarm bot: "<Name> (nf1-swarm)" <name@nf1-swarm.bot>
#   3. if this shell belongs to an agent (HERMES_HOME=.../profiles/<agent>), the COMMITTER is
#      that agent. Catches Milo committing as Otto, and an agent falling back to the human's
#      ~/.gitconfig. (Author may differ: a cherry-pick keeps the original author.)
#   4. the Co-authored-by: Gregory Way trailer is present
# A commit by a human (Gregory's email as author AND committer, no agent profile in the
# environment) is exempt from all of it.
# Bypass: `git commit --no-verify` skips every commit-msg hook; do not use it for bot commits.
set -u

MSG_FILE="$1"
HUMAN_EMAIL="gregory.way@gmail.com"
TRAILER="Co-authored-by: Gregory Way <${HUMAN_EMAIL}>"

# Which agent is running this shell? HERMES_HOME=/.../profiles/<agent> (absent for a human).
PROFILE=""
if [[ "${HERMES_HOME:-}" =~ /profiles/([A-Za-z0-9_-]+)/?$ ]]; then
  PROFILE="$(tr '[:upper:]' '[:lower:]' <<<"${BASH_REMATCH[1]}")"
fi

name_of()  { sed -E 's/ <.*//' <<<"$1"; }
email_of() { sed -E 's/^[^<]*<([^>]*)>.*/\1/' <<<"$1"; }

fail() {
  {
    echo ""
    echo "ERROR: $1"
    shift
    for line in "$@"; do echo "  $line"; done
    echo ""
    echo "Fix: create your worktree with  scripts/new_worktree.sh ${PROFILE:-<agent>} <branch>  (sets the"
    echo "identity for that worktree only), or fix this one with"
    echo "  scripts/new_worktree.sh --identity-only ${PROFILE:-<agent>}"
    echo "Do NOT run plain 'git config user.name': it writes to the config every agent shares."
    echo "Per-command alternative: GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL in the environment."
  } >&2
  exit 1
}

AUTHOR_IDENT=$(git var GIT_AUTHOR_IDENT 2>/dev/null) || fail "cannot determine the commit author." \
  "Git has no author identity for this worktree."
COMMITTER_IDENT=$(git var GIT_COMMITTER_IDENT 2>/dev/null) || fail "cannot determine the committer." \
  "Git has no committer identity for this worktree."

A_NAME=$(name_of "$AUTHOR_IDENT");       A_EMAIL=$(email_of "$AUTHOR_IDENT")
C_NAME=$(name_of "$COMMITTER_IDENT");    C_EMAIL=$(email_of "$COMMITTER_IDENT")

# Human exemption: only when no agent profile is present, so an agent that fell back to the
# human's global git identity is NOT exempt.
if [[ -z "$PROFILE" && "$A_EMAIL" == "$HUMAN_EMAIL" && "$C_EMAIL" == "$HUMAN_EMAIL" ]]; then
  exit 0
fi

bot_ok() {  # $1 name, $2 email
  [[ "$1" =~ ^([A-Z][A-Za-z]*)\ \(nf1-swarm\)$ ]] || return 1
  local first; first="$(tr '[:upper:]' '[:lower:]' <<<"${BASH_REMATCH[1]}")"
  [[ "$2" == "${first}@nf1-swarm.bot" ]]
}

bot_ok "$A_NAME" "$A_EMAIL" || fail "the commit author is not a swarm identity." \
  "author: $A_NAME <$A_EMAIL>" \
  "expected: <Name> (nf1-swarm) <name@nf1-swarm.bot>, e.g. Emily (nf1-swarm) <emily@nf1-swarm.bot>"
bot_ok "$C_NAME" "$C_EMAIL" || fail "the committer is not a swarm identity." \
  "committer: $C_NAME <$C_EMAIL>" \
  "expected: <Name> (nf1-swarm) <name@nf1-swarm.bot>"

if [[ -n "$PROFILE" ]]; then
  EXPECT_NAME="$(tr '[:lower:]' '[:upper:]' <<<"${PROFILE:0:1}")${PROFILE:1} (nf1-swarm)"
  EXPECT_EMAIL="${PROFILE}@nf1-swarm.bot"
  if [[ "$C_NAME" != "$EXPECT_NAME" || "$C_EMAIL" != "$EXPECT_EMAIL" ]]; then
    fail "this commit would be attributed to the wrong agent." \
      "you are running as:  $EXPECT_NAME <$EXPECT_EMAIL>   (from HERMES_HOME)" \
      "git would commit as: $C_NAME <$C_EMAIL>" \
      "Another agent's setting is overriding yours (a shared 'git config', or GIT_CONFIG_GLOBAL" \
      "pointing at another profile)."
  fi
fi

grep -qF "$TRAILER" "$MSG_FILE" || {
  echo "" >&2
  echo "ERROR: missing Co-authored-by trailer." >&2
  echo "All bot commits must include:" >&2
  echo "" >&2
  echo "  $TRAILER" >&2
  echo "" >&2
  echo "The commit template at .github/commit_template.txt adds it when you run 'git commit'" >&2
  echo "without -m. When using -m, append the trailer manually." >&2
  exit 1
}
exit 0
