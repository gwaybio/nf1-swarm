#!/usr/bin/env bash
# Create a git worktree for an agent with that agent's commit identity already set.
#
#   scripts/new_worktree.sh <agent> <branch> [suffix] [--base <ref>]
#       worktree at <repo>-<agent>[-<suffix>] next to the shared checkout, new branch <branch>
#       from origin/main (or --base), identity set for THAT worktree only
#   scripts/new_worktree.sh --identity-only <agent> [worktree-path]
#       give an existing worktree (default: the current one) the agent's identity
#
# The identity goes in the worktree's own config (extensions.worktreeConfig +
# `git config --worktree`), which outranks the shared .git/config. The same run installs the
# commit-msg hook (scripts/enforce_coauthor.sh) and the pre-push hook (scripts/refuse_main_push.sh,
# the copies next to this script) into the shared hooks dir. The branch is created with --no-track
# (no upstream) and the worktree gets push.default=current. If the SHARED config has
# push.default=upstream (or tracking/matching) it is changed to current: with a branch whose
# upstream is origin/main, upstream makes even `git push origin <branch>` update main, and a
# worktree made by plain `git worktree add` never gets the per-worktree setting.
set -euo pipefail
# Inherited repository-location variables would redirect every git call below.
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOOK_SRC="$SCRIPT_DIR/enforce_coauthor.sh"
PREPUSH_SRC="$SCRIPT_DIR/refuse_main_push.sh"

die() { echo "new_worktree.sh: $*" >&2; exit 1; }

valid_agent() { [[ "$1" =~ ^[a-z][a-z0-9_-]*$ ]] || die "agent must be lower case, e.g. emily (got '$1')"; }
display_name() { local a="$1"; echo "$(tr '[:lower:]' '[:upper:]' <<<"${a:0:1}")${a:1} (nf1-swarm)"; }

COMMON=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) \
  || die "run this from inside the nf1-swarm repository"

set_identity() {  # $1 worktree path, $2 agent
  local wt="$1" agent="$2" name email
  name=$(display_name "$agent"); email="${agent}@nf1-swarm.bot"
  git --git-dir="$COMMON" config extensions.worktreeConfig true
  git -C "$wt" config --worktree user.name "$name"
  git -C "$wt" config --worktree user.email "$email"
  # A plain `git push` must never target the base branch: push the branch of the same name.
  git -C "$wt" config --worktree push.default current
}

# Git runs hooks from core.hooksPath when it is set, not from $COMMON/hooks: a guard installed
# anywhere else is silently inactive. Accept only a value that is the shared hooks directory.
check_hooks_path() {
  local hp abs
  hp=$(git --git-dir="$COMMON" config --get core.hooksPath 2>/dev/null || true)
  [[ -n "$hp" ]] || return 0
  hp="${hp/#\~/$HOME}"
  [[ "$hp" == /* ]] || hp="$(cd "$COMMON/.." && pwd)/$hp"          # relative: from the main worktree
  abs=$(cd "$hp" 2>/dev/null && pwd -P || true)
  [[ -n "$abs" && "$abs" == "$(cd "$COMMON/hooks" 2>/dev/null && pwd -P || true)" ]] && return 0
  die "core.hooksPath is set to '$hp': git runs hooks from there, not from $COMMON/hooks, so the" \
      "guards would not run. Unset it (git config --unset core.hooksPath, in the scope that sets it:" \
      "git config --show-origin core.hooksPath) or move the hooks there yourself, then rerun."
}

# $1 source hook, $2 hook name, $3 text only our hooks contain, $4 chain (yes|no).
# A differing hook that is not ours is never overwritten: with chain=yes it becomes <hook>.local
# (the new hook runs it after its own check); otherwise setup stops and asks for a manual merge.
install_hook() {
  local src="$1" name="$2" marker="$3" chain="$4" dest="$COMMON/hooks/$2" tmp keep=""
  [[ -f "$src" ]] || die "hook source $src not found"
  mkdir -p "$COMMON/hooks"
  if cmp -s "$src" "$dest" 2>/dev/null; then chmod +x "$dest"; return 0; fi
  if [[ -f "$dest" ]] && ! grep -q "$marker" "$dest"; then
    [[ "$chain" == yes ]] || die "an existing $name hook that is not nf1-swarm's is in $dest; merge the two by hand, then rerun"
    [[ ! -e "$dest.local" ]] || die "$dest and $dest.local both exist and neither is nf1-swarm's; merge them by hand, then rerun"
    keep="$dest.local"
  fi
  tmp="$(mktemp "$COMMON/hooks/.$name.XXXXXX")"
  # stage a complete executable copy first; nothing existing is touched until that worked
  if ! { cp "$src" "$tmp" && chmod +x "$tmp"; }; then
    rm -f "$tmp"; die "could not install the $name hook into $COMMON/hooks"
  fi
  [[ -z "$keep" ]] || mv "$dest" "$keep" || { rm -f "$tmp"; die "could not keep the existing $name hook as $keep"; }
  if ! mv -f "$tmp" "$dest"; then
    rm -f "$tmp"; [[ -z "$keep" ]] || mv "$keep" "$dest"
    die "could not install the $name hook into $COMMON/hooks"
  fi
  [[ -z "$keep" ]] || echo "kept the existing $name hook as $keep; the guard runs it after its own check"
  echo "installed $name hook -> $dest"
}

install_hooks() {
  check_hooks_path
  install_hook "$HOOK_SRC" commit-msg "attribution check for the nf1-swarm bots" no
  install_hook "$PREPUSH_SRC" pre-push NF1_ALLOW_MAIN_PUSH yes
  # Shared push.default: upstream/tracking/matching can send a branch to origin/main.
  local pd
  pd=$(git --git-dir="$COMMON" config --local --get push.default 2>/dev/null || true)
  case "$pd" in
    upstream|tracking|matching)
      git --git-dir="$COMMON" config --local push.default current
      echo "shared .git/config: push.default $pd -> current" ;;
  esac
}

warn_leaks() {  # $1 agent
  local agent="$1" v
  if v=$(git --git-dir="$COMMON" config --local --get user.name 2>/dev/null); then
    echo "warning: the SHARED .git/config still sets user.name='$v'." >&2
    echo "         Worktrees made by this script ignore it, but other worktrees fall back to it." >&2
    echo "         One-time cleanup:  git config --local --unset-all user.name; git config --local --unset-all user.email" >&2
  fi
  if [[ -n "${GIT_CONFIG_GLOBAL:-}" && "$GIT_CONFIG_GLOBAL" != */profiles/"${agent}"/gitconfig ]]; then
    echo "warning: GIT_CONFIG_GLOBAL=$GIT_CONFIG_GLOBAL is not ${agent}'s profile." >&2
    echo "         It is overridden here by the worktree identity, but check your launcher environment." >&2
  fi
}

report() {  # $1 worktree path
  echo "identity in $1:"
  echo "  author    $(git -C "$1" var GIT_AUTHOR_IDENT | sed -E 's/ [0-9]+ [-+][0-9]{4}$//')"
  echo "  committer $(git -C "$1" var GIT_COMMITTER_IDENT | sed -E 's/ [0-9]+ [-+][0-9]{4}$//')"
}

if [[ "${1:-}" == "--identity-only" ]]; then
  [[ $# -ge 2 && $# -le 3 ]] || die "usage: new_worktree.sh --identity-only <agent> [worktree-path]"
  agent="$2"; valid_agent "$agent"
  wt="${3:-$(git rev-parse --show-toplevel)}"
  [[ -e "$wt/.git" ]] || die "$wt is not a git worktree"
  install_hooks
  set_identity "$wt" "$agent"
  warn_leaks "$agent"
  report "$wt"
  exit 0
fi

base="origin/main"; args=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) [[ $# -ge 2 ]] || die "--base needs a ref"; base="$2"; shift 2 ;;
    -*) die "unknown option $1" ;;
    *) args+=("$1"); shift ;;
  esac
done
[[ ${#args[@]} -ge 2 && ${#args[@]} -le 3 ]] || die "usage: new_worktree.sh <agent> <branch> [suffix] [--base <ref>]"
agent="${args[0]}"; branch="${args[1]}"; suffix="${args[2]:-}"
valid_agent "$agent"
[[ "$branch" != "main" ]] || die "never create a worktree on main"

main_top=$(cd "$COMMON/.." && pwd)
path="$(dirname "$main_top")/$(basename "$main_top")-${agent}${suffix:+-$suffix}"
[[ ! -e "$path" ]] || die "$path already exists (one worktree per task; remove it first)"

install_hooks      # repository-level and idempotent: done first, so a failure leaves no worktree behind
git --git-dir="$COMMON" fetch --quiet origin 2>/dev/null || echo "warning: could not fetch origin; using local refs" >&2
created=0
rollback() {  # a failure after the worktree exists removes it again, so the same command can be rerun
  if [[ $created -eq 1 ]]; then
    echo "new_worktree.sh: failed after creating $path; removing it and branch $branch" >&2
    git --git-dir="$COMMON" worktree remove --force "$path" 2>/dev/null || true
    git --git-dir="$COMMON" branch -D "$branch" >/dev/null 2>&1 || true
  fi
}
trap rollback EXIT
git --git-dir="$COMMON" worktree add --no-track -b "$branch" "$path" "$base" >/dev/null
created=1
set_identity "$path" "$agent"
warn_leaks "$agent"
created=0
echo "worktree: $path (branch $branch from $base)"
report "$path"
