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
import re
import subprocess
import sys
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


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _scan_max_id(prefix: str, folder: Path, repo_root: Path | None = None) -> int:
    pattern = ACCEPTED_ID_RE if prefix == "A" else REJECTED_ID_RE
    max_num = 0
    if folder.is_dir():
        for f in folder.rglob(f"{prefix}*.json"):
            m = pattern.match(f.stem)
            if m:
                max_num = max(max_num, int(m.group(1)))

    # Also check origin/main so parallel worktrees never collide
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
    """Atomically reserve the next A#### or AR#### ID using a filesystem lock."""
    if prefix not in ("A", "AR"):
        raise ValueError(f"Unsupported prefix '{prefix}'; expected 'A' or 'AR'.")
    sub = "accepted" if prefix == "A" else "rejected"
    target_dir = assertions_dir / sub
    target_dir.mkdir(parents=True, exist_ok=True)
    lock_path = assertions_dir / ".id_lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with open(lock_path, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            next_num = _scan_max_id(prefix, target_dir, repo_root=repo_root) + 1
            return f"{prefix}{next_num:04d}"
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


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
    lock_path = assertions_dir / ".id_lock"
    date_val = date_str or _today_utc()

    with open(lock_path, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            new_id = f"A{_scan_max_id('A', accepted_dir, repo_root=repo_root) + 1:04d}"
            record = json.loads(src_path.read_text(encoding="utf-8"))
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

            # Handle supersession cleanly (superseded file may live in any verdict subfolder)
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
                old_path.write_text(json.dumps(old_rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

            dest_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            src_path.unlink()
            return dest_path
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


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
    lock_path = assertions_dir / ".id_lock"
    date_val = date_str or _today_utc()

    with open(lock_path, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            new_id = f"AR{_scan_max_id('AR', rejected_dir, repo_root=repo_root) + 1:04d}"
            record = json.loads(src_path.read_text(encoding="utf-8"))
            record["assertion_id"] = new_id
            record["status"] = "rejected"
            record.setdefault("curation_history", []).append(
                {"event": "rejected", "agent": agent, "date": date_val, "note": reason}
            )
            dest_path = rejected_dir / f"{new_id}.json"
            dest_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            src_path.unlink()
            return dest_path
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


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
