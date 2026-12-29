#!/usr/bin/env bash
# pre-push hook: refuse a push to main on a remote that changes the agent harness (AGENTS.md,
# .agents/, or anything under .hermes/: souls, skills, profile files) or scientific governance (the three
# scientific-governance/ directories that define a correct claim, claims/schema.json, assertions/schema.json,
# benchmarks/mcp_oracle/questions/approved/, DESIGN.md, .github/CODEOWNERS), or that deletes main.
# Everything else may be pushed to main (Gregory, 2026-12-04: trust the engineering harness; keep things loose).
# Keep HARNESS_RE and CODEOWNERS in step.
# Installed ONCE into the shared hooks dir ($(git rev-parse --git-common-dir)/hooks/pre-push),
# which every worktree uses, by scripts/new_worktree.sh.
# Source of truth: this file.
#
# It looks at the DESTINATION ref of every ref being pushed (git feeds them on stdin), so it
# catches every way of reaching main: `git push` or `git push origin <branch>` when the branch's
# upstream is origin/main and push.default=upstream, `HEAD:main`, `+<ref>:main`, a delete of main.
#
# Those changes reach main through a PR. A direct push of one needs Gregory's approval:
#     NF1_ALLOW_MAIN_PUSH=1 git push origin main
# Bypass: `git push --no-verify` skips every pre-push hook; do not use it.
set -u
input="$(cat)"          # kept so a pre-push.local hook can receive the same refs
HARNESS_RE='^(AGENTS\.md|\.agents/|\.hermes/|DESIGN\.md$|\.github/CODEOWNERS$|claims/schema\.json$|assertions/schema\.json$|benchmarks/mcp_oracle/questions/approved/|scientific-governance/(scientific-claim-rules|claim-validation-harness|approved-graph-snapshots)/)'
ZERO=0000000000000000000000000000000000000000
refused=()
while read -r local_ref local_sha remote_ref remote_sha; do
  [[ "${remote_ref:-}" == refs/heads/main ]] || continue
  if [[ "$local_sha" == "$ZERO" ]]; then refused+=("(delete) -> $remote_ref: deleting main"); continue; fi
  if [[ "$remote_sha" == "$ZERO" ]]; then refused+=("$local_ref -> $remote_ref: main does not exist on the remote"); continue; fi
  if ! touched="$(git diff --name-only --no-renames "$remote_sha" "$local_sha" 2>/dev/null)"; then
    refused+=("$local_ref -> $remote_ref: cannot compare with the remote main (fetch first)"); continue
  fi
  hit="$(grep -E "$HARNESS_RE" <<<"$touched" | head -3 | tr '\n' ' ')" || true
  [[ -n "$hit" ]] && refused+=("$local_ref -> $remote_ref: changes the agent harness or scientific governance: $hit")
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
  echo "  Changes to the agent harness (AGENTS.md, .agents/, .hermes/) and to scientific governance"
  echo "  (scientific-governance/ rules, harness and snapshots, claims/schema.json, assertions/schema.json,"
  echo "  benchmarks/mcp_oracle/questions/approved/, DESIGN.md, .github/CODEOWNERS)"
  echo "  reach main through a pull request. Everything else may be pushed to main."
  echo "  If you meant to push your branch: git push origin <branch>:<branch>"
  echo "  and remove the upstream:  git branch --unset-upstream"
  echo "  Gregory-approved direct push:  NF1_ALLOW_MAIN_PUSH=1 git push origin main"
} >&2
exit 1
