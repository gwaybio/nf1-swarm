#!/usr/bin/env python3
"""Atomic software-assigned Assertion ID allocator and lifecycle helper (H3).

Mirrors scripts/reserve_claim_id.py: Stan never invents Assertion IDs; software assigns
`pending_<8hex>` on proposal, `A0001+` on Agnes acceptance, and `AR0001+` on rejection,
recording every lifecycle transition (`proposed`, `returned`, `revised`, `accepted`,
`rejected`, `superseded`) in `curation_history`.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HARNESS_DIR = REPO_ROOT / "scientific-governance" / "claim-validation-harness"
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import assertion_validator as av  # noqa: E402

DEFAULT_ASSERTIONS_DIR = REPO_ROOT / "assertions"
ACCEPTED_ID_RE = re.compile(r"^A(\d{4,})$")
REJECTED_ID_RE = re.compile(r"^AR(\d{4,})$")

# Optional explicit override for the local counter JSON path (useful in tests/tooling).
COUNTER_FILE: Path | None = None
LOCK_FILENAME = "nf1_assertion_id.lock"
COUNTER_FILENAME = "nf1_assertion_counters.json"
_THREAD_LOCK = threading.Lock()


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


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


def _resolve_counter_paths(
    assertions_dir: Path,
    repo_root: Path | None,
) -> tuple[Path, Path]:
    """Return (counter_json_path, lock_file_path).

    - If COUNTER_FILE is explicitly set, use it (and a sibling .lock file).
    - If repo_root is provided and assertions_dir lives inside repo_root, store under
      `<git-common-dir>` (falling back to `repo_root / ".git"` in non-git temp dirs) so
      all git worktrees share one host-wide flock lock and monotonic counter.
    - Otherwise (e.g. unit tests with a tmp_path assertions_dir and repo_root=None),
      store inside assertions_dir so tests never touch the real repo's lock/counter.
    """
    if COUNTER_FILE is not None:
        cp = Path(COUNTER_FILE)
        return cp, cp.with_suffix(".lock")
    if repo_root is not None and _is_within(assertions_dir, repo_root):
        common = _git_common_dir(repo_root)
        if common is None:
            common = repo_root / ".git"
        return common / COUNTER_FILENAME, common / LOCK_FILENAME
    return assertions_dir / f".{COUNTER_FILENAME}", assertions_dir / f".{LOCK_FILENAME}"


def _read_counters(counter_path: Path) -> dict[str, int]:
    if not counter_path.exists():
        return {"A": 0, "AR": 0}
    raw = json.loads(counter_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Counter file {counter_path} must contain a JSON object")
    out: dict[str, int] = {}
    for key in ("A", "AR"):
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


def _scan_max_id(prefix: str, folder: Path, repo_root: Path | None = None) -> int:
    pattern = ACCEPTED_ID_RE if prefix == "A" else REJECTED_ID_RE
    max_num = 0
    if folder.is_dir():
        for f in folder.rglob(f"{prefix}*.json"):
            m = pattern.match(f.stem)
            if m:
                max_num = max(max_num, int(m.group(1)))

    # Also check origin/main so parallel worktrees never collide with already-pushed IDs
    if repo_root is not None and (repo_root / ".git").exists():
        rel = f"assertions/{folder.name}"
        try:
            out = subprocess.check_output(
                ["git", "ls-tree", "-r", "--name-only", "origin/main", rel + "/"],
                cwd=repo_root,
                stderr=subprocess.DEVNULL,
            ).decode("utf-8")
            for line in out.splitlines():
                stem = Path(line).stem
                m = pattern.match(stem)
                if m:
                    max_num = max(max_num, int(m.group(1)))
        except Exception:
            pass
    return max_num


def reserve_next_id(prefix: str, assertions_dir: Path = DEFAULT_ASSERTIONS_DIR, repo_root: Path | None = REPO_ROOT) -> str:
    """Atomically reserve the next A#### or AR#### ID using a shared cross-worktree lock & counter."""
    if prefix not in ("A", "AR"):
        raise ValueError(f"Unsupported prefix '{prefix}'; expected 'A' or 'AR'.")
    sub = "accepted" if prefix == "A" else "rejected"
    target_dir = assertions_dir / sub
    target_dir.mkdir(parents=True, exist_ok=True)

    effective_repo_root = (
        repo_root if (repo_root is not None and _is_within(assertions_dir, repo_root)) else None
    )
    counter_path, lock_path = _resolve_counter_paths(assertions_dir, repo_root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with _THREAD_LOCK:
        with open(lock_path, "a+", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                stored = _read_counters(counter_path)
                scan_max = _scan_max_id(prefix, target_dir, repo_root=effective_repo_root)
                next_num = max(stored[prefix], scan_max) + 1
                updated = dict(stored)
                updated[prefix] = next_num
                _write_counters(counter_path, updated)
                return f"{prefix}{next_num:04d}"
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


reserve_assertion_id = reserve_next_id


def propose_assertion(
    data: dict,
    *,
    agent: str = "Stan",
    date_str: str | None = None,
    note: str = "Initial Assertion proposal",
    assertions_dir: Path = DEFAULT_ASSERTIONS_DIR,
    claims_dir: Path = av.DEFAULT_CLAIMS_DIR,
    validate: bool = True,
) -> Path:
    """Assign a software pending_<8hex> ID, record 'proposed' history, validate, and write."""
    pending_dir = assertions_dir / "pending"
    pending_dir.mkdir(parents=True, exist_ok=True)
    aid = f"pending_{uuid.uuid4().hex[:8]}"
    record = dict(data)
    record["schema_version"] = record.get("schema_version") or "1.0.0"
    record["assertion_id"] = aid
    record["status"] = "pending"
    history = list(record.get("curation_history") or [])
    history.append({"event": "proposed", "agent": agent, "date": date_str or _today_utc(), "note": note})
    record["curation_history"] = history

    out_path = pending_dir / f"{aid}.json"
    if validate:
        res = av.validate_assertion_dict(record, file_path=out_path, claims_dir=claims_dir)
        if not res.ok:
            raise ValueError("Assertion failed H2 validation:\n" + "\n".join(f"  - {e}" for e in res.errors))

    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path


def return_assertion(
    pending_id: str,
    *,
    reason: str,
    agent: str = "Agnes",
    date_str: str | None = None,
    assertions_dir: Path = DEFAULT_ASSERTIONS_DIR,
) -> Path:
    """Record an Agnes return event on a pending Assertion without removing it."""
    path = assertions_dir / "pending" / f"{pending_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Pending assertion not found: {path}")
    record = json.loads(path.read_text(encoding="utf-8"))
    record.setdefault("curation_history", []).append(
        {"event": "returned", "agent": agent, "date": date_str or _today_utc(), "note": reason}
    )
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def accept_assertion(
    pending_id: str,
    *,
    agent: str = "Agnes",
    note: str = "Accepted after independent curation",
    date_str: str | None = None,
    supersedes: str | None = None,
    assertions_dir: Path = DEFAULT_ASSERTIONS_DIR,
    claims_dir: Path = av.DEFAULT_CLAIMS_DIR,
    repo_root: Path | None = REPO_ROOT,
) -> Path:
    """Validate, atomically assign A####, move pending -> accepted, and optionally supersede an older A####."""
    src_path = assertions_dir / "pending" / f"{pending_id}.json"
    if not src_path.is_file():
        raise FileNotFoundError(f"Pending assertion not found: {src_path}")

    accepted_dir = assertions_dir / "accepted"
    accepted_dir.mkdir(parents=True, exist_ok=True)
    effective_repo_root = (
        repo_root if (repo_root is not None and _is_within(assertions_dir, repo_root)) else None
    )
    counter_path, lock_path = _resolve_counter_paths(assertions_dir, repo_root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    date_val = date_str or _today_utc()

    # Atomically claim exclusive ownership of the pending file within this worktree.
    src_lock = src_path.with_suffix(".lock")
    os.rename(src_path, src_lock)

    try:
        with _THREAD_LOCK:
            with open(lock_path, "a+", encoding="utf-8") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                try:
                    stored = _read_counters(counter_path)
                    scan_max = _scan_max_id("A", accepted_dir, repo_root=effective_repo_root)
                    next_num = max(stored["A"], scan_max) + 1
                    new_id = f"A{next_num:04d}"

                    record = json.loads(src_lock.read_text(encoding="utf-8"))
                    record["assertion_id"] = new_id
                    record["status"] = "accepted"
                    if supersedes:
                        record["supersedes"] = supersedes
                    record.setdefault("curation_history", []).append(
                        {"event": "accepted", "agent": agent, "date": date_val, "note": note}
                    )
                    verdict = record.get("verdict")
                    if isinstance(verdict, str) and verdict:
                        dest_dir = accepted_dir / verdict
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        dest_path = dest_dir / f"{new_id}.json"
                    else:
                        dest_path = accepted_dir / f"{new_id}.json"
                    res = av.validate_assertion_dict(record, file_path=dest_path, claims_dir=claims_dir)
                    if not res.ok:
                        raise ValueError("Accepted assertion failed H2 validation:\n" + "\n".join(f"  - {e}" for e in res.errors))

                    # Verify superseded target exists before advancing the shared counter
                    old_path: Path | None = None
                    old_rec: dict | None = None
                    if supersedes:
                        matches = sorted(accepted_dir.rglob(f"{supersedes}.json"))
                        if not matches:
                            raise FileNotFoundError(f"Superseded assertion not found under {accepted_dir}: {supersedes}.json")
                        old_path = matches[0]
                        old_rec = json.loads(old_path.read_text(encoding="utf-8"))
                        old_rec["status"] = "superseded"
                        old_rec["superseded_by"] = new_id
                        old_rec.setdefault("curation_history", []).append(
                            {"event": "superseded", "agent": agent, "date": date_val, "note": f"Superseded by {new_id}"}
                        )

                    updated = dict(stored)
                    updated["A"] = next_num
                    _write_counters(counter_path, updated)

                    if old_path is not None and old_rec is not None:
                        old_path.write_text(json.dumps(old_rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

                    dest_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    src_lock.unlink()
                    return dest_path
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    except Exception:
        if src_lock.exists() and not src_path.exists():
            os.rename(src_lock, src_path)
        raise


def reject_assertion(
    pending_id: str,
    *,
    reason: str,
    agent: str = "Agnes",
    date_str: str | None = None,
    assertions_dir: Path = DEFAULT_ASSERTIONS_DIR,
    repo_root: Path | None = REPO_ROOT,
) -> Path:
    """Atomically assign AR#### and move pending -> rejected with rejection rationale."""
    src_path = assertions_dir / "pending" / f"{pending_id}.json"
    if not src_path.is_file():
        raise FileNotFoundError(f"Pending assertion not found: {src_path}")

    rejected_dir = assertions_dir / "rejected"
    rejected_dir.mkdir(parents=True, exist_ok=True)
    effective_repo_root = (
        repo_root if (repo_root is not None and _is_within(assertions_dir, repo_root)) else None
    )
    counter_path, lock_path = _resolve_counter_paths(assertions_dir, repo_root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    date_val = date_str or _today_utc()

    src_lock = src_path.with_suffix(".lock")
    os.rename(src_path, src_lock)

    try:
        with _THREAD_LOCK:
            with open(lock_path, "a+", encoding="utf-8") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                try:
                    stored = _read_counters(counter_path)
                    scan_max = _scan_max_id("AR", rejected_dir, repo_root=effective_repo_root)
                    next_num = max(stored["AR"], scan_max) + 1
                    new_id = f"AR{next_num:04d}"

                    record = json.loads(src_lock.read_text(encoding="utf-8"))
                    record["assertion_id"] = new_id
                    record["status"] = "rejected"
                    record.setdefault("curation_history", []).append(
                        {"event": "rejected", "agent": agent, "date": date_val, "note": reason}
                    )
                    updated = dict(stored)
                    updated["AR"] = next_num
                    _write_counters(counter_path, updated)

                    dest_path = rejected_dir / f"{new_id}.json"
                    dest_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    src_lock.unlink()
                    return dest_path
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    except Exception:
        if src_lock.exists() and not src_path.exists():
            os.rename(src_lock, src_path)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Software-assigned Assertion ID & lifecycle helper (H3).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_acc = sub.add_parser("accept", help="Accept a pending Assertion -> A####")
    p_acc.add_argument("pending_id")
    p_acc.add_argument("--agent", default="Agnes")
    p_acc.add_argument("--note", default="Accepted after independent curation")
    p_acc.add_argument("--supersedes", default=None)

    p_rej = sub.add_parser("reject", help="Reject a pending Assertion -> AR####")
    p_rej.add_argument("pending_id")
    p_rej.add_argument("--reason", required=True)
    p_rej.add_argument("--agent", default="Agnes")

    p_ret = sub.add_parser("return", help="Return a pending Assertion to Stan for revision")
    p_ret.add_argument("pending_id")
    p_ret.add_argument("--reason", required=True)
    p_ret.add_argument("--agent", default="Agnes")

    args = parser.parse_args(argv)
    if args.cmd == "accept":
        dest = accept_assertion(args.pending_id, agent=args.agent, note=args.note, supersedes=args.supersedes)
        print(f"Accepted -> {dest}")
    elif args.cmd == "reject":
        dest = reject_assertion(args.pending_id, reason=args.reason, agent=args.agent)
        print(f"Rejected -> {dest}")
    elif args.cmd == "return":
        dest = return_assertion(args.pending_id, reason=args.reason, agent=args.agent)
        print(f"Returned -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
