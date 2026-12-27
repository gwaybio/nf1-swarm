#!/usr/bin/env python3
"""Close open [DIRK] paper issues whose claims are accepted and built into the live Neo4j graph.

WHY:
  By swarm policy, a [DIRK] paper issue stays open until every claim from that paper is
  curated (0 claims left in claims/pending/) and written to the live Neo4j graph by Kim.
  Historically nothing closed those issues automatically after a rebuild.

WHAT IT DOES:
  1. Counts accepted claims per bare PMID in claims/accepted/*.json (optionally intersected
     with `built_pmids` from scripts/build_graph.py) and collects PMIDs still in claims/pending/*.json.
  2. Lists open GitHub issues via `gh issue list` and selects ONLY issues whose title starts
     with `[DIRK]` and contains `PMID:<digits>` where accepted_count >= 1 and pending_count == 0.
  3. With `--apply` (or `apply=True`), closes each selected issue via `gh issue close` with a
     `[Kim] STATUS: CLOSED` comment citing the claim count and git commit SHA (no `@` handles).
     Without `--apply`, prints a dry-run summary without touching GitHub.

WHAT IT DELIBERATELY DOES NOT DO:
  - Never closes non-[DIRK] issues ([DESIGN], [EMILY], [MILO], [GRAUDE], etc.).
  - Never closes a [DIRK] issue that still has any claim in claims/pending/ (in-flight,
    Archie-held, Rey-blocked, or pending secondary leads) or 0 accepted claims.
  - Never runs during dry runs, `--check`, or scratch-port graph builds.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PMID_RE = re.compile(r"PMID[:\s]*(\d{7,9})", re.IGNORECASE)
_BARE_PMID_RE = re.compile(r"(\d{7,9})")


def _norm_pmid(val: object) -> str | None:
    if not val:
        return None
    m = _BARE_PMID_RE.search(str(val))
    return m.group(1) if m else None


def scan_claim_pmids(root: Path = ROOT) -> tuple[Counter[str], set[str]]:
    """Return (accepted_counts_by_pmid, pending_pmids) from claims/accepted and claims/pending."""
    accepted: Counter[str] = Counter()
    for p in sorted((root / "claims" / "accepted").glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        pm = _norm_pmid(d.get("source_pmid"))
        if pm:
            accepted[pm] += 1

    pending: set[str] = set()
    for p in sorted((root / "claims" / "pending").glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        pm = _norm_pmid(d.get("source_pmid"))
        if pm:
            pending.add(pm)

    return accepted, pending


def select_closable_issues(
    open_issues: list[dict],
    accepted_counts: Counter[str],
    pending_pmids: set[str],
    built_pmids: set[str] | None = None,
) -> list[dict]:
    """Select open [DIRK] issues whose PMID is in the built graph and has 0 pending claims."""
    closable: list[dict] = []
    for iss in sorted(open_issues, key=lambda x: int(x["number"])):
        title = str(iss.get("title") or "")
        if not title.startswith("[DIRK]"):
            continue
        m = _PMID_RE.search(title)
        if not m:
            continue
        pmid = m.group(1)
        if built_pmids is not None and pmid not in built_pmids:
            continue
        count = accepted_counts.get(pmid, 0)
        if count < 1 or pmid in pending_pmids:
            continue
        closable.append({
            "number": int(iss["number"]),
            "pmid": pmid,
            "accepted_count": count,
            "title": title,
        })
    return closable


def _git_short_sha(root: Path) -> str:
    res = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout.strip() or "unknown"


def fetch_open_issues(root: Path = ROOT, limit: int = 1000) -> list[dict]:
    res = subprocess.run(
        ["gh", "issue", "list", "--state", "open", "--limit", str(limit), "--json", "number,title"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


def close_issue(number: int, pmid: str, accepted_count: int, commit_sha: str, root: Path = ROOT) -> None:
    comment = (
        f"[Kim] STATUS: CLOSED — All {accepted_count} accepted claim(s) for PMID:{pmid} "
        f"are now in the live Neo4j knowledge graph (commit {commit_sha})."
    )
    subprocess.run(
        ["gh", "issue", "close", str(number), "--comment", comment],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )


def close_graphed_issues(
    root: Path = ROOT,
    built_pmids: set[str] | None = None,
    apply: bool = False,
    commit_sha: str | None = None,
) -> dict:
    """Find and optionally close open [DIRK] issues whose claims are all accepted and graphed."""
    accepted_counts, pending_pmids = scan_claim_pmids(root)
    open_issues = fetch_open_issues(root)
    closable = select_closable_issues(open_issues, accepted_counts, pending_pmids, built_pmids=built_pmids)
    sha = commit_sha or _git_short_sha(root)

    closed: list[int] = []
    errors: list[dict] = []
    if apply and closable:
        def _close_one(item: dict) -> tuple[int, dict | None]:
            try:
                close_issue(item["number"], item["pmid"], item["accepted_count"], sha, root=root)
                return item["number"], None
            except Exception as exc:
                return item["number"], {"number": item["number"], "pmid": item["pmid"], "error": str(exc)}

        with ThreadPoolExecutor(max_workers=min(8, len(closable))) as pool:
            for number, err in pool.map(_close_one, closable):
                if err is None:
                    closed.append(number)
                else:
                    errors.append(err)

    return {
        "mode": "apply" if apply else "dry_run",
        "commit_sha": sha,
        "eligible": len(closable),
        "closed_count": len(closed),
        "closed_issues": closed,
        "errors": errors,
        "candidates": closable,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Close open [DIRK] issues whose claims are accepted and in live Neo4j.")
    ap.add_argument("--apply", action="store_true", help="Actually close matching issues (default: dry run)")
    ap.add_argument("--root", type=Path, default=ROOT, help="Repository root containing claims/")
    ap.add_argument("--json", action="store_true", dest="as_json", help="Print JSON summary")
    args = ap.parse_args(argv)

    res = close_graphed_issues(root=args.root, apply=args.apply)
    if args.as_json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"close_graphed_issues ({res['mode']}): eligible={res['eligible']}, "
            f"closed={res['closed_count']}, errors={len(res['errors'])}"
        )
        for err in res["errors"]:
            print(f"  ERROR #{err['number']} (PMID:{err['pmid']}): {err['error']}", file=sys.stderr)
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
