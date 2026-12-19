#!/usr/bin/env python3
"""
Claim ID lifecycle management.

Four stages:
  1. Extraction — Dirk deposits a claim with a temporary 8-char hex pending_id.
                  No C#### is assigned yet; the counter does not advance.
  2. Acceptance — Rey calls accept_claim(). C#### is assigned atomically from
                  the local flock-guarded counter, file is moved to claims/accepted/C####.json.
  3. Rejection  — Rey calls reject_claim(). R#### is assigned atomically from a
                  separate local flock-guarded counter, file is moved to claims/rejected/R####.json.
                  R#### claims never consume C#### IDs.
  4. Resurrection — a resurrected R#### claim goes back to pending with a new
                    pending_id, then through the normal accept path. The new
                    accepted claim carries resurrected_from = "R####".

The counter state and lock file live under `<git-common-dir>` so all git worktrees
share one lock and counter without requiring a Neo4j connection. Under the lock,
the counter is always floored to the highest existing C####+ / R####+ across the
claim directories (and `origin/main` when running against the repo) so IDs never
collide or go backwards.

Usage (Dirk — extraction):
    from scripts.reserve_claim_id import generate_pending_id
    claim["pending_id"] = generate_pending_id()   # e.g. "a3f8c21b"
    # save to claims/pending/pending_<hex>.json

Usage (Rey — acceptance):
    from scripts.reserve_claim_id import accept_claim
    cid = accept_claim("a3f8c21b", curated_by="rey", curation_date="2026-11-21")

Usage (Rey — rejection):
    from scripts.reserve_claim_id import reject_claim
    rid = reject_claim("a3f8c21b", rejection_class="structural",
                       rejection_reason="Predicate not in edge_constraints")
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import subprocess
import threading
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neo4j import Session

REPO_ROOT     = Path(__file__).parent.parent
PENDING_DIR   = REPO_ROOT / "claims" / "pending"
SECONDARY_DIR = REPO_ROOT / "claims" / "secondary"
ACCEPTED_DIR  = REPO_ROOT / "claims" / "accepted"
REJECTED_DIR  = REPO_ROOT / "claims" / "rejected"

_DEFAULT_PENDING_DIR   = PENDING_DIR
_DEFAULT_SECONDARY_DIR = SECONDARY_DIR
_DEFAULT_ACCEPTED_DIR  = ACCEPTED_DIR
_DEFAULT_REJECTED_DIR  = REJECTED_DIR

# Optional explicit override for the local counter JSON path (useful in tests/tooling).
COUNTER_FILE: Path | None = None

_PENDING_PREFIX = "pending_"
_ID_RE = re.compile(r"(C|R)(\d{4,})")
_THREAD_LOCK = threading.Lock()


# ── ID generators ─────────────────────────────────────────────────────────────

def generate_pending_id() -> str:
    """Return an 8-char lowercase hex string for a new pending claim."""
    return secrets.token_hex(4)


def pending_filename(pending_id: str) -> Path:
    return PENDING_DIR / f"{_PENDING_PREFIX}{pending_id}.json"


def secondary_filename(pending_id: str) -> Path:
    return SECONDARY_DIR / f"{_PENDING_PREFIX}{pending_id}.json"


def format_claim_id(prefix: str, value: int) -> str:
    """Format a positive integer counter value as '<prefix><4+ zero-padded digits>'."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Counter value must be a positive integer, got {value!r}")
    return f"{prefix}{value:04d}"


def _using_repo_dirs() -> bool:
    return (
        PENDING_DIR == _DEFAULT_PENDING_DIR
        and SECONDARY_DIR == _DEFAULT_SECONDARY_DIR
        and ACCEPTED_DIR == _DEFAULT_ACCEPTED_DIR
        and REJECTED_DIR == _DEFAULT_REJECTED_DIR
    )


def _git_common_dir(repo_root: Path) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    out = res.stdout.strip()
    return Path(out) if out else None


def _resolve_counter_paths() -> tuple[Path, Path]:
    """Return (counter_json_path, lock_file_path).

    - If COUNTER_FILE is explicitly set, use it (and a sibling .lock file).
    - If running against the real repo directories, store under <git-common-dir>
      so all git worktrees share one lock and counter.
    - Otherwise (e.g. monkeypatched tmp_path dirs in tests), store inside
      ACCEPTED_DIR.parent so tests never touch the real repo's lock/counter.
    """
    if COUNTER_FILE is not None:
        counter_path = Path(COUNTER_FILE)
        return counter_path, counter_path.with_suffix(".lock")
    if _using_repo_dirs():
        common = _git_common_dir(REPO_ROOT)
        if common is not None:
            return (
                common / "nf1-swarm-claim-counters.json",
                common / "nf1-swarm-claim-counters.lock",
            )
    base = ACCEPTED_DIR.parent
    return (
        base / ".nf1-swarm-claim-counters.json",
        base / ".nf1-swarm-claim-counters.lock",
    )


def _record_id(top: dict[str, int], value: object) -> None:
    if not isinstance(value, str):
        return
    m = _ID_RE.fullmatch(value)
    if m:
        key = "claim_id" if m.group(1) == "C" else "rejection_id"
        top[key] = max(top[key], int(m.group(2)))


def _counter_floor() -> dict[str, int]:
    """Highest C####+ and R####+ across claim dirs (and origin/main when on repo dirs)."""
    top = {"claim_id": 0, "rejection_id": 0}
    use_repo = _using_repo_dirs()

    filename_dirs = [
        d for d, default in (
            (ACCEPTED_DIR, _DEFAULT_ACCEPTED_DIR),
            (REJECTED_DIR, _DEFAULT_REJECTED_DIR),
        )
        if use_repo or d != default
    ]
    json_dirs = [
        d for d, default in (
            (PENDING_DIR, _DEFAULT_PENDING_DIR),
            (SECONDARY_DIR, _DEFAULT_SECONDARY_DIR),
        )
        if use_repo or d != default
    ]

    for d in filename_dirs:
        if not d.is_dir():
            continue
        with os.scandir(d) as it:
            for entry in it:
                if entry.name.endswith(".json"):
                    _record_id(top, entry.name[:-5])

    for d in json_dirs:
        if not d.is_dir():
            continue
        with os.scandir(d) as it:
            for entry in it:
                if not entry.name.endswith((".json", ".lock")):
                    continue
                _record_id(top, Path(entry.name).stem)
                try:
                    data = json.loads(Path(entry.path).read_text())
                except (OSError, ValueError):
                    data = None
                if isinstance(data, dict):
                    _record_id(top, data.get("claim_id"))
                    _record_id(top, data.get("resurrected_from"))

    if use_repo:
        try:
            res = subprocess.run(
                [
                    "git", "-C", str(REPO_ROOT), "ls-tree", "--name-only",
                    "origin/main",
                    "claims/accepted/", "claims/rejected/",
                    "claims/pending/", "claims/secondary/",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError):
            res = None
        if res is not None:
            for line in res.stdout.splitlines():
                if line.endswith(".json"):
                    name = line.rsplit("/", 1)[-1][:-5]
                    _record_id(top, name)

    return top


def _read_counters(counter_path: Path) -> dict[str, int]:
    if not counter_path.exists():
        return {"claim_id": 0, "rejection_id": 0}
    raw = json.loads(counter_path.read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"Counter file {counter_path} must contain a JSON object")
    out: dict[str, int] = {}
    for key in ("claim_id", "rejection_id"):
        val = raw.get(key, 0)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"Counter '{key}' must be a non-negative integer, got {val!r}")
        out[key] = val
    return out


def _write_counters(counter_path: Path, data: dict[str, int]) -> None:
    counter_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = counter_path.with_name(
        f".{counter_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, counter_path)


def _next_local_counter(counter_name: str, prefix: str) -> str:
    """Atomically increment a local flock-guarded counter and return the formatted ID."""
    if counter_name not in ("claim_id", "rejection_id"):
        raise ValueError(f"Unknown counter name: {counter_name!r}")
    counter_path, lock_path = _resolve_counter_paths()
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with _THREAD_LOCK:
        with open(lock_path, "a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                stored = _read_counters(counter_path)
                floor = _counter_floor()
                updated = {
                    "claim_id": max(stored["claim_id"], floor["claim_id"]),
                    "rejection_id": max(stored["rejection_id"], floor["rejection_id"]),
                }
                next_val = updated[counter_name] + 1
                updated[counter_name] = next_val
                _write_counters(counter_path, updated)
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    return format_claim_id(prefix, next_val)


def next_claim_id(session: Session | None = None) -> str:
    """Atomically increment the local claim_id counter and return the next C####+ ID.

    The optional ``session`` parameter is accepted for backward compatibility and ignored.
    """
    _ = session
    return _next_local_counter("claim_id", "C")


# ── Claim lifecycle ───────────────────────────────────────────────────────────

def accept_claim(
    pending_id: str,
    session: Session | None = None,
    curated_by: str = "rey",
    curation_date: str | None = None,
) -> str:
    """
    Accept a pending claim.

    Assigns the next C#### ID (via the local flock-guarded 'claim_id' counter), sets
    status='accepted', appends an `accepted` event (agent curated_by, date
    curation_date) to curation_history, then atomically moves the file to
    claims/accepted/C####.json. A human acceptor makes the claim's agent_type
    manual_validation_of_automated_agent (claim_contract.yaml agent_type), unless a
    person wrote it (manual_agent).

    The optional ``session`` parameter is accepted for backward compatibility and ignored.

    Uses an OS-level rename (atomic on POSIX) of the pending file to a
    lock-name first, so a competing call for the same pending_id fails
    before any terminal record is written.

    Refuses (ValueError) a claim with source_tier "secondary": it restates a review's citation
    and cannot be accepted (claim_contract.yaml source_tier). The refusal happens before any
    counter moves, and the pending file is put back.

    Returns the assigned C#### ID.
    """
    _ = session
    src = pending_filename(pending_id)
    if not src.exists():
        sec_src = secondary_filename(pending_id)
        if sec_src.exists():
            src = sec_src
        else:
            raise FileNotFoundError(f"Pending claim not found: {src}")

    # Atomically claim exclusive ownership by renaming the pending file.
    # If two callers race, the second rename raises FileNotFoundError.
    lock = src.with_suffix(".lock")
    os.rename(src, lock)

    try:
        claim = json.loads(lock.read_text())
        if claim.get("source_tier") == "secondary":
            raise ValueError(
                f"Cannot accept pending claim {pending_id}: source_tier is 'secondary' "
                "(it restates a cited paper; extract from the primary paper instead)"
            )
        cid = _next_local_counter("claim_id", "C")

        claim["claim_id"]      = cid
        claim["status"]        = "accepted"
        claim["pending_id"]    = None
        claim["curation_history"] = list(claim.get("curation_history") or []) + [
            {"event": "accepted", "date": curation_date or date.today().isoformat(), "agent": curated_by}]
        if curated_by == "human" and claim.get("agent_type") == "text_mining_agent":
            claim["agent_type"] = "manual_validation_of_automated_agent"

        dest = ACCEPTED_DIR / f"{cid}.json"
        dest.write_text(json.dumps(claim, indent=2) + "\n")
        lock.unlink()
    except Exception:
        # Restore pending file so the claim is not lost on failure
        os.rename(lock, src)
        raise

    return cid


def reject_claim(
    pending_id: str,
    session: Session | None = None,
    rejection_class: str = "",
    rejection_reason: str = "",
    agent: str = "rey",
    rejection_date: str | None = None,
) -> str:
    """
    Reject a pending claim.

    Assigns the next R#### ID (via the local flock-guarded 'rejection_id' counter), sets
    status='rejected' and appends a `rejected` event (agent, date, rejection_class,
    reason) to curation_history, then moves the file to claims/rejected/R####.json.
    rejection_date defaults to today.

    The optional ``session`` parameter is accepted for backward compatibility and ignored;
    callers may omit it via keyword arguments or pass ``rejection_class`` directly as
    the second positional argument.

    Uses the same atomic-rename lock as accept_claim.

    Returns the assigned R#### ID.
    """
    if isinstance(session, str) and session in ("structural", "biological") and not rejection_reason:
        rejection_reason = rejection_class
        rejection_class = session
        session = None
    _ = session

    if rejection_class not in ("structural", "biological"):
        raise ValueError(
            f"rejection_class must be 'structural' or 'biological', got {rejection_class!r}"
        )

    src = pending_filename(pending_id)
    if not src.exists():
        sec_src = secondary_filename(pending_id)
        if sec_src.exists():
            src = sec_src
        else:
            raise FileNotFoundError(f"Pending claim not found: {src}")

    lock = src.with_suffix(".lock")
    os.rename(src, lock)

    try:
        claim = json.loads(lock.read_text())
        rid = _next_local_counter("rejection_id", "R")

        claim["claim_id"]        = rid
        claim["status"]          = "rejected"
        claim["pending_id"]      = None
        event = {"event": "rejected", "date": rejection_date or date.today().isoformat(), "agent": agent,
                 "rejection_class": rejection_class}
        if rejection_reason:
            event["reason"] = rejection_reason
        claim["curation_history"] = list(claim.get("curation_history") or []) + [event]

        dest = REJECTED_DIR / f"{rid}.json"
        dest.write_text(json.dumps(claim, indent=2) + "\n")
        lock.unlink()
    except Exception:
        os.rename(lock, src)
        raise

    return rid


def resurrect_claim(rejected_id: str, reason: str, agent: str = "rey",
                    resurrection_date: str | None = None) -> str:
    """
    Move a rejected R#### claim back to pending with a fresh pending_id.

    Sets resurrected_from = R####, clears claim_id, resets status to 'pending', and appends a
    `resurrected` event (agent, date, reason) to curation_history. The reason is required and cites
    the new paper. Returns the new pending_id. Rey calls accept_claim() on it after re-grounding.
    """
    if not str(reason or "").strip():
        raise ValueError("a resurrected event needs a reason (cite the new paper)")
    src = REJECTED_DIR / f"{rejected_id}.json"
    if not src.exists():
        raise FileNotFoundError(f"Rejected claim not found: {src}")

    claim = json.loads(src.read_text())
    new_pending_id = generate_pending_id()

    claim["pending_id"]       = new_pending_id   # Fix: must set before writing
    claim["resurrected_from"] = rejected_id
    claim["claim_id"]         = None
    claim["status"]           = "pending"
    # The history keeps the rejected event (the only home of the rejection fields) and gains the resurrected one
    claim["curation_history"] = list(claim.get("curation_history") or []) + [
        {"event": "resurrected", "date": resurrection_date or date.today().isoformat(), "agent": agent,
         "reason": reason}]

    dest = pending_filename(new_pending_id)
    dest.write_text(json.dumps(claim, indent=2) + "\n")
    src.unlink()
    return new_pending_id
