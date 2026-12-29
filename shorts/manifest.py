#!/usr/bin/env python3
"""Deterministic Assertion-to-Short production ledger (`shorts/manifest.csv`).

Scans `assertions/accepted/{established,supported,conflicting,refuted}/A####.json`
(excluding `insufficient/` verified gaps), tracks Short production status per
Assertion, and flags rows as `stale=true` if an Assertion is superseded or its
pinned `corpus_commit` changes.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DEFAULT_MANIFEST = ROOT / "manifest.csv"
ELIGIBLE_VERDICTS = ("established", "supported", "conflicting", "refuted")
VALID_STATUSES = ("queued", "draft", "approved", "uploaded_private", "published", "skipped")
FIELDNAMES = [
    "assertion_id",
    "verdict",
    "independent_study_count",
    "status",
    "stale",
    "superseded_by",
    "assertion_commit",
    "story_path",
    "youtube_id",
    "question",
    "notes",
]


def _sort_key(aid: str) -> tuple[int, str]:
    digits = "".join(ch for ch in aid if ch.isdigit())
    return (int(digits) if digits else 0, aid)


def scan_assertions(repo: Path = REPO) -> dict[str, dict[str, str]]:
    """Return metadata for all accepted non-insufficient Assertions."""
    accepted_dir = repo / "assertions" / "accepted"
    found: dict[str, dict[str, str]] = {}
    if not accepted_dir.is_dir():
        return found
    for verdict in ELIGIBLE_VERDICTS:
        folder = accepted_dir / verdict
        if not folder.is_dir():
            continue
        for fp in sorted(folder.glob("A*.json")):
            raw = json.loads(fp.read_text())
            if raw.get("status") != "accepted":
                continue
            aid = str(raw.get("assertion_id") or fp.stem)
            found[aid] = {
                "assertion_id": aid,
                "verdict": str(raw.get("verdict") or verdict),
                "independent_study_count": str(raw.get("independent_study_count", "")),
                "superseded_by": str(raw.get("superseded_by") or ""),
                "assertion_commit": str((raw.get("derivation") or {}).get("corpus_commit") or ""),
                "question": " ".join(str(raw.get("question") or "").split()),
            }
    return found


def read_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    rows: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            aid = (row.get("assertion_id") or "").strip()
            if aid:
                rows[aid] = {k: (row.get(k) or "").strip() for k in FIELDNAMES}
    return rows


def write_manifest(rows: list[dict[str, str]], path: Path = DEFAULT_MANIFEST) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in FIELDNAMES})


def sync_manifest(
    repo: Path = REPO,
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    write: bool = False,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Merge live accepted Assertions with existing manifest rows and compute staleness."""
    live = scan_assertions(repo)
    existing = read_manifest(manifest_path)

    merged: list[dict[str, str]] = []
    added = 0
    stale_count = 0

    all_ids = sorted(set(live) | set(existing), key=_sort_key)
    for aid in all_ids:
        prev = existing.get(aid)
        cur = live.get(aid)
        if cur is None:
            # Assertion was removed or moved out of accepted/; preserve row as stale.
            row = dict(prev)
            row["stale"] = "true"
            if "removed" not in row["notes"].lower():
                row["notes"] = (row["notes"] + "; assertion no longer in accepted/").lstrip("; ")
            stale_count += 1
            merged.append(row)
            continue

        if prev is None:
            added += 1
            is_stale = bool(cur["superseded_by"])
            row = {
                "assertion_id": aid,
                "verdict": cur["verdict"],
                "independent_study_count": cur["independent_study_count"],
                "status": "skipped" if cur["superseded_by"] else "queued",
                "stale": "true" if is_stale else "false",
                "superseded_by": cur["superseded_by"],
                "assertion_commit": cur["assertion_commit"],
                "story_path": "",
                "youtube_id": "",
                "question": cur["question"],
                "notes": "",
            }
        else:
            commit_changed = (
                bool(prev["assertion_commit"])
                and bool(cur["assertion_commit"])
                and prev["assertion_commit"] != cur["assertion_commit"]
                and prev["status"] in ("draft", "approved", "uploaded_private", "published")
            )
            superseded = bool(cur["superseded_by"])
            is_stale = superseded or commit_changed
            row = {
                "assertion_id": aid,
                "verdict": cur["verdict"],
                "independent_study_count": cur["independent_study_count"],
                "status": prev["status"] or "queued",
                "stale": "true" if is_stale else "false",
                "superseded_by": cur["superseded_by"],
                "assertion_commit": cur["assertion_commit"],
                "story_path": prev["story_path"],
                "youtube_id": prev["youtube_id"],
                "question": cur["question"],
                "notes": prev["notes"],
            }
        if row["stale"] == "true":
            stale_count += 1
        merged.append(row)

    if write:
        write_manifest(merged, manifest_path)

    counts: dict[str, int] = {"total": len(merged), "added": added, "stale": stale_count}
    for st in VALID_STATUSES:
        counts[st] = sum(1 for r in merged if r["status"] == st)
    return merged, counts


def update_row(
    assertion_id: str,
    *,
    status: str | None = None,
    story_path: str | None = None,
    youtube_id: str | None = None,
    notes: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, str]:
    rows = read_manifest(manifest_path)
    aid = assertion_id.strip().upper()
    if aid not in rows:
        raise ValueError(f"Assertion {aid} not found in {manifest_path}; run `sync --write` first.")
    row = rows[aid]
    if status is not None:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status {status!r}; choose from {VALID_STATUSES}")
        row["status"] = status
    if story_path is not None:
        row["story_path"] = story_path
    if youtube_id is not None:
        row["youtube_id"] = youtube_id
    if notes is not None:
        row["notes"] = notes
    ordered = [rows[k] for k in sorted(rows, key=_sort_key)]
    write_manifest(ordered, manifest_path)
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sync = sub.add_parser("sync", help="Sync manifest with assertions/accepted/")
    p_sync.add_argument("--write", action="store_true", help="Write updated manifest CSV")

    sub.add_parser("status", help="Show counts by status and verdict")

    p_next = sub.add_parser("next", help="List top queued non-stale Assertions")
    p_next.add_argument("--limit", type=int, default=5)
    p_next.add_argument("--verdict", choices=ELIGIBLE_VERDICTS)

    p_upd = sub.add_parser("update", help="Update one Assertion row in the manifest")
    p_upd.add_argument("--id", required=True, dest="assertion_id")
    p_upd.add_argument("--status", choices=VALID_STATUSES)
    p_upd.add_argument("--story", dest="story_path")
    p_upd.add_argument("--youtube-id", dest="youtube_id")
    p_upd.add_argument("--notes")

    args = parser.parse_args(argv)
    if args.cmd == "sync":
        _, counts = sync_manifest(REPO, args.manifest, write=args.write)
        print(json.dumps(counts, indent=2))
        return 0
    if args.cmd == "status":
        rows = list(read_manifest(args.manifest).values())
        by_status = {st: sum(1 for r in rows if r["status"] == st) for st in VALID_STATUSES}
        by_verdict = {v: sum(1 for r in rows if r["verdict"] == v) for v in ELIGIBLE_VERDICTS}
        stale = sum(1 for r in rows if r["stale"] == "true")
        print(json.dumps({"total": len(rows), "stale": stale, "by_status": by_status, "by_verdict": by_verdict}, indent=2))
        return 0
    if args.cmd == "next":
        rows = [
            r for r in read_manifest(args.manifest).values()
            if r["status"] == "queued" and r["stale"] != "true"
            and (not args.verdict or r["verdict"] == args.verdict)
        ]
        # Prioritize established -> supported -> conflicting -> refuted, then highest study count
        order = {v: i for i, v in enumerate(ELIGIBLE_VERDICTS)}
        rows.sort(
            key=lambda r: (
                order.get(r["verdict"], 99),
                -(int(r["independent_study_count"]) if r["independent_study_count"].isdigit() else 0),
                _sort_key(r["assertion_id"]),
            )
        )
        for r in rows[: args.limit]:
            print(f"{r['assertion_id']} [{r['verdict']}, n={r['independent_study_count']}] {r['question']}")
        return 0
    if args.cmd == "update":
        row = update_row(
            args.assertion_id,
            status=args.status,
            story_path=args.story_path,
            youtube_id=args.youtube_id,
            notes=args.notes,
            manifest_path=args.manifest,
        )
        print(json.dumps(row, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
