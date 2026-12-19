#!/usr/bin/env python3
"""Check the folder invariants of claims/pending, claims/secondary, claims/accepted and claims/rejected.

claim_validator.py validates each claim file in isolation, so it cannot see a claim that
sits in the wrong folder or in two folders at once. This script checks the things only a
look across files and folders can catch. It is NOT part of the protected validator
(scientific-governance/claim-validation-harness/); it is ordinary infrastructure.

Invariants
  pending/    pending_<pending_id>.json; status 'pending', 'under_verification' or 'verified';
              pending_id set; claim_id null; source_tier must NOT be 'secondary'
  secondary/  pending_<pending_id>.json; status 'pending', 'under_verification' or 'verified';
              pending_id set; claim_id null; source_tier must be 'secondary'
  rejected/   R####+.json (4+ digits); status 'rejected'; claim_id equals the file name;
              pending_id null. Exception: the three legacy files in LEGACY_REJECTED_IDS may
              keep their old C#### name (see below); no other C####+ is allowed here.
  accepted/   C####+.json (4+ digits); status 'accepted'; claim_id equals the file name; pending_id null
  all         no (source, normalised claim_text) pair appears in more than one FOLDER,
              where source is source_pmid (else source_doi)

Usage:
    uv run python scripts/check_claim_folders.py                 # check claims/
    uv run python scripts/check_claim_folders.py --claims-dir X  # check another tree
Exit status: 0 = all invariants hold, 1 = violations found, 2 = cannot read a claims dir.
The last line of output is always a one-line summary.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("pending", "secondary", "accepted", "rejected")
PENDING_STATUSES = ("pending", "under_verification", "verified")

# Claims rejected before R#### ids existed. They keep their original C#### ids, and are the only
# C#### names allowed in rejected/. This is a closed list of exact ids, NOT a pattern, so a new
# C#### file in rejected/ still fails. Renaming them would break provenance: migration 002
# refers to C0005 by text in the graph. Decision recorded on #130 (Gregory, via Graude).
# Do not add to this list; every new rejection gets an R####.
LEGACY_REJECTED_IDS = {
    "C0004": "rejected before R#### ids existed (PMID 2116237)",
    "C0005": "rejected before R#### ids existed (PMID 2116237); migration 002 references it by text",
    "C0012": "rejected before R#### ids existed (PMID 32187457)",
}
DUPLICATE_PREFIX = "same claim"
PENDING_NAME = re.compile(r"^pending_([0-9a-f]{8})\.json$")
ACCEPTED_NAME = re.compile(r"^(C[0-9]{4,})\.json$")
REJECTED_NAME = re.compile(r"^(R[0-9]{4,})\.json$")


def normalise_text(text) -> str:
    """Comparable form of claim_text: NFKC, case-folded, whitespace collapsed, final period dropped."""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = re.sub(r"\s+", " ", t).strip().casefold()
    return t.rstrip(".").strip()


def claim_key(claim: dict):
    """(source, normalised claim_text), or None if the claim has nothing to compare on."""
    source = claim.get("source_pmid") or claim.get("source_doi")
    text = normalise_text(claim.get("claim_text"))
    if not source or not text:
        return None
    return (str(source).strip().lower(), text)


def _check_one(folder: str, path: Path, claim: dict) -> list[str]:
    errs: list[str] = []
    status = claim.get("status")
    claim_id = claim.get("claim_id")
    pending_id = claim.get("pending_id")
    name = path.name

    if folder == "pending":
        m = PENDING_NAME.match(name)
        if not m:
            errs.append(f"file name must be pending_<8 hex>.json, got {name}")
        if status not in PENDING_STATUSES:
            errs.append(f"status is {status!r}, must be one of {list(PENDING_STATUSES)} in pending/")
        if not pending_id:
            errs.append("pending_id is not set")
        elif m and pending_id != m.group(1):
            errs.append(f"pending_id {pending_id!r} does not match the file name")
        if claim_id is not None:
            errs.append(f"claim_id is {claim_id!r}, must be null for a pending claim")
        if claim.get("source_tier") == "secondary":
            errs.append("source_tier is 'secondary'; secondary claims belong in claims/secondary/, not pending/")
    elif folder == "secondary":
        m = PENDING_NAME.match(name)
        if not m:
            errs.append(f"file name must be pending_<8 hex>.json, got {name}")
        if status not in PENDING_STATUSES:
            errs.append(f"status is {status!r}, must be one of {list(PENDING_STATUSES)} in secondary/")
        if not pending_id:
            errs.append("pending_id is not set")
        elif m and pending_id != m.group(1):
            errs.append(f"pending_id {pending_id!r} does not match the file name")
        if claim_id is not None:
            errs.append(f"claim_id is {claim_id!r}, must be null for a secondary claim")
        if claim.get("source_tier") != "secondary":
            errs.append(f"source_tier is {claim.get('source_tier')!r}, must be 'secondary' in secondary/")
    elif folder == "rejected":
        m = REJECTED_NAME.match(name)
        legacy = ACCEPTED_NAME.match(name)          # C####+.json (closed allowlist below)
        if not m and legacy and legacy.group(1) in LEGACY_REJECTED_IDS:
            m = legacy                              # allowlisted legacy id: same claim_id rule applies
        elif not m:
            errs.append(f"file name must be R####+.json, got {name}")
        if status != "rejected":
            errs.append(f"status is {status!r}, must be 'rejected' in rejected/")
        if m and claim_id != m.group(1):
            errs.append(f"claim_id {claim_id!r} does not match the file name {name}")
        if pending_id is not None:
            errs.append(f"pending_id is {pending_id!r}, must be null once rejected")
    elif folder == "accepted":
        m = ACCEPTED_NAME.match(name)
        if not m:
            errs.append(f"file name must be C####+.json, got {name}")
        if status != "accepted":
            errs.append(f"status is {status!r}, must be 'accepted' in accepted/")
        if m and claim_id != m.group(1):
            errs.append(f"claim_id {claim_id!r} does not match the file name {name}")
        if pending_id is not None:
            errs.append(f"pending_id is {pending_id!r}, must be null once accepted")
    return errs


def check(claims_dir: Path) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Return ({'folder/file': [violation, ...]}, {'folder': file count})."""
    problems: dict[str, list[str]] = defaultdict(list)
    counts: dict[str, int] = {}
    seen: dict[tuple, list[tuple[str, str]]] = defaultdict(list)  # key -> [(folder, file)]

    for folder in FOLDERS:
        d = claims_dir / folder
        if not d.is_dir():
            raise FileNotFoundError(f"{d} does not exist")
        # iterdir, not glob: Path.glob swallows PermissionError, so an unreadable folder would look
        # empty and the check would report OK without having checked anything.
        files = sorted(p for p in d.iterdir() if p.name.endswith(".json") and p.is_file())
        counts[folder] = len(files)
        for path in files:
            rel = f"{folder}/{path.name}"
            try:
                claim = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                problems[rel].append(f"cannot parse JSON: {e}")
                continue
            if not isinstance(claim, dict):
                problems[rel].append("top level of the file is not a JSON object")
                continue
            problems[rel].extend(_check_one(folder, path, claim))
            key = claim_key(claim)
            if key:
                seen[key].append((folder, path.name))

    for key, where in seen.items():
        folders = {f for f, _ in where}
        if len(folders) < 2:
            continue
        # A claim in accepted/ or rejected/ has already been decided, so the copy still sitting in
        # pending/ or secondary/ is the stale one: report that side only. If neither is involved
        # (accepted vs rejected) nothing says which is right, so report both.
        flagged = [(f, n) for f, n in where if f in ("pending", "secondary")] or where
        for folder, fname in flagged:
            others = sorted(f"{f}/{n}" for f, n in where if (f, n) != (folder, fname))
            problems[f"{folder}/{fname}"].append(
                f"{DUPLICATE_PREFIX} (source {key[0]}, same text) also in {', '.join(others)}"
            )
    return {k: v for k, v in problems.items() if v}, counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--claims-dir", type=Path, default=REPO_ROOT / "claims",
                    help="directory containing pending/, secondary/, accepted/, rejected/ (default: claims/)")
    args = ap.parse_args(argv)

    try:
        problems, counts = check(args.claims_dir)
    except OSError as e:  # missing folder, or one that cannot be listed or read: never "OK"
        print(f"ERROR: {e}", file=sys.stderr)
        print("claim folder check: could not run")
        return 2

    for rel in sorted(problems):
        print(f"  FAIL  {rel}")
        for msg in problems[rel]:
            print(f"        {msg}")
    total = sum(counts.values())
    folder_summary = ", ".join(f"{counts[f]} {f}" for f in FOLDERS)
    if problems:
        dup = sum(any(m.startswith(DUPLICATE_PREFIX) for m in msgs) for msgs in problems.values())
        other = len(problems) - dup
        print(f"\nclaim folder check: FAILED, {len(problems)} of {total} files violate an invariant "
              f"({dup} duplicate a claim in another folder, {other} with wrong status or metadata "
              f"for their folder); {folder_summary}")
        return 1
    print(f"claim folder check: OK, {total} files, all invariants hold ({folder_summary})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
