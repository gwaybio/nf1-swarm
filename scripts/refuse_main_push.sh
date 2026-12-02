#!/usr/bin/env bash
# pre-push hook: refuse any push that would update (or delete) main on a remote.
# Installed ONCE into the shared hooks dir ($(git rev-parse --git-common-dir)/hooks/pre-push),
# which every worktree uses, by scripts/new_worktree.sh or scripts/install_hooks.sh.
# Source of truth: this file.
#
# It looks at the DESTINATION ref of every ref being pushed (git feeds them on stdin), so it
# catches every way of reaching main: `git push` or `git push origin <branch>` when the branch's
# upstream is origin/main and push.default=upstream, `HEAD:main`, `+<ref>:main`, a delete of main.
#
# Reserved for Gregory-approved curation merges: set NF1_ALLOW_MAIN_PUSH=1 for that one push.
#     NF1_ALLOW_MAIN_PUSH=1 git push origin main
# Agents never set it for ordinary work: work goes on a branch and reaches main through a PR.
# Bypass: `git push --no-verify` skips every pre-push hook; do not use it.
set -u
input="$(cat)"          # kept so a pre-push.local hook can receive the same refs
PROTECTED=(refs/heads/main)
refused=()
while read -r local_ref local_sha remote_ref remote_sha; do
  [[ -n "${remote_ref:-}" ]] || continue
  for p in "${PROTECTED[@]}"; do
    if [[ "$remote_ref" == "$p" ]]; then
      refused+=("${local_ref:-(delete)} -> $remote_ref")
    fi
  done
done <<<"$input"

# An earlier hook of the same name that new_worktree.sh kept as pre-push.local runs after this check.
run_local() {
  local l; l="$(dirname "$0")/pre-push.local"
  [[ -x "$l" ]] || return 0
  printf '%s\n' "$input" | "$l" "$@"
}

[[ ${#refused[@]} -eq 0 ]] && { run_local "$@"; exit $?; }
if [[ "${NF1_ALLOW_MAIN_PUSH:-}" == "1" ]]; then
  echo "pre-push: NF1_ALLOW_MAIN_PUSH=1, allowing: ${refused[*]}" >&2
  run_local "$@"; exit $?
fi
{
  echo ""
  echo "ERROR: this push would update main on '${1:-the remote}': ${refused[*]}"
  echo ""
  echo "  Work reaches main through a pull request, never a direct push."
  echo "  Most likely cause: your branch's upstream is origin/main and push.default=upstream,"
  echo "  so even 'git push origin <branch>' targets main. Push to the branch of the same name:"
  echo "      git push origin <branch>:<branch>"
  echo "  and remove the upstream:  git branch --unset-upstream"
  echo "  Gregory-approved curation merges only:  NF1_ALLOW_MAIN_PUSH=1 git push origin main"
} >&2
exit 1
