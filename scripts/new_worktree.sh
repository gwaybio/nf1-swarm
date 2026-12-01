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

install_hook() {  # $1 source hook file, $2 hook name (commit-msg | pre-push)
  local src="$1" name="$2" dest="$COMMON/hooks/$2"
  [[ -f "$src" ]] || die "hook source $src not found"
  mkdir -p "$COMMON/hooks"
  if ! cmp -s "$src" "$dest" 2>/dev/null; then
    if [[ -f "$dest" && ! -e "$dest.replaced" ]]; then
      cp -p "$dest" "$dest.replaced"      # keep a differing existing hook; it is not run by the new one
      echo "kept the previous $name hook as $dest.replaced"
    fi
    local tmp; tmp="$(mktemp "$COMMON/hooks/.$name.XXXXXX")"
    # complete file, executable, swapped in atomically; a failed step must stop setup, not be skipped
    if ! { cp "$src" "$tmp" && chmod +x "$tmp" && mv -f "$tmp" "$dest"; }; then
      rm -f "$tmp"
      die "could not install the $name hook into $COMMON/hooks"
    fi
    echo "installed $name hook -> $dest"
  fi
  chmod +x "$dest"
}

install_hooks() {
  install_hook "$HOOK_SRC" commit-msg
  install_hook "$PREPUSH_SRC" pre-push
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
  set_identity "$wt" "$agent"
  install_hooks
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

git --git-dir="$COMMON" fetch --quiet origin 2>/dev/null || echo "warning: could not fetch origin; using local refs" >&2
git --git-dir="$COMMON" worktree add --no-track -b "$branch" "$path" "$base" >/dev/null
set_identity "$path" "$agent"
install_hooks
warn_leaks "$agent"
echo "worktree: $path (branch $branch from $base)"
report "$path"
