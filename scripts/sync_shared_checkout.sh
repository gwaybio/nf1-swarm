#!/usr/bin/env bash
# Keep the shared checkout (~/repos/nf1-swarm) equal to origin/main.
# Every agent profile reads skills from it, so it must never lag. Run by cron every 5 minutes.
# Fast-forward only: it never resets, stashes or discards anything. If the checkout is dirty or
# has diverged it logs why and leaves it alone, so someone sees it instead of it rotting silently.
set -u
REPO="${NF1_SHARED_CHECKOUT:-$HOME/repos/nf1-swarm}"
LOG="${NF1_SYNC_LOG:-$HOME/.hermes/logs/sync_shared_checkout.log}"
mkdir -p "$(dirname "$LOG")"
log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
cd "$REPO" || { log "ERROR no such repo $REPO"; exit 1; }
git fetch -q origin || { log "ERROR fetch failed"; exit 1; }
[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || { log "WARN not on main ($(git rev-parse --abbrev-ref HEAD)); left alone"; exit 0; }
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] && exit 0
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "WARN tracked files modified, not updating: $(git status --porcelain --untracked-files=no | awk '{print $2}' | tr '\n' ' ')"; exit 0
fi
if git merge --ff-only -q origin/main 2>>"$LOG"; then log "OK fast-forwarded to $(git rev-parse --short HEAD)"; else log "WARN cannot fast-forward (diverged?)"; fi
