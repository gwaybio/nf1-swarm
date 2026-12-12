#!/usr/bin/env python3
"""On-demand local PR review helper for gwaybio/nf1-swarm.

Supports two subcommands:
  - fetch: retrieve PR metadata, changed files, unified diff, PR-category
    classification (Agent Harness / Scientific Governance / Category 3),
    relevant cross-check files, and commentable diff hunk lines.
  - post:  validate a structured JSON review payload (`summary`, `comments`),
    strictly reject `@`-handles, enforce `event == "COMMENT"`, validate every
    `(path, side, line)` against the actual PR diff hunks (routing out-of-diff
    findings cleanly into the review summary body instead of triggering a
    GitHub 422), and post native inline review threads via `gh api`.

Used both from the terminal and by Antigravity's `scripts/workflows/review_pr.py`
workflow, working identically on PRs opened by Hermes, Antigravity, or humans.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "gwaybio/nf1-swarm"

# Keep aligned with AGENTS.md, .github/CODEOWNERS, and scripts/refuse_main_push.sh.
AGENT_HARNESS_RE = re.compile(r"^(AGENTS\.md|\.agents/|\.hermes/)")
SKILLS_PATH_RE = re.compile(r"^\.hermes/agentic_harness/skills/")
SCIENTIFIC_GOVERNANCE_RE = re.compile(
    r"^(\.github/CODEOWNERS$"
    r"|DESIGN\.md$"
    r"|claims/schema\.json$"
    r"|scientific-governance/(scientific-claim-rules|claim-validation-harness|approved-graph-snapshots)/)"
)

# Rejects GitHub @mentions (e.g. "@gwaybio", "@milo", "(@org/team)") while
# allowing email addresses ("milo@nf1-swarm.bot") and GitHub Action refs
# ("actions/checkout@v7") where "@" is immediately preceded by an identifier char.
AT_HANDLE_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])@[A-Za-z0-9][A-Za-z0-9_-]*(?:/[A-Za-z0-9_-]+)?"
)

HUNK_HEADER_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@"
)

ALLOWED_SIDES = {"RIGHT", "LEFT"}


def _unquote_diff_path(raw: str) -> str:
    """Decode a git diff path (strip optional surrounding quotes and a/ or b/ prefix)."""
    path = raw.strip()
    if path.startswith('"') and path.endswith('"') and len(path) >= 2:
        # Handle basic git C-quoting escapes (e.g. \", \\, \t)
        inner = path[1:-1]
        path = bytes(inner, "utf-8").decode("unicode_escape")
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path


def _normalize_rel_path(path: str) -> str:
    """Normalize a repo-relative path string."""
    norm = path.strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def classify_pr_categories(changed_files: list[str]) -> dict[str, Any]:
    """Classify changed files into nf1-swarm's 3 PR categories.

    Returns:
      - categories: ordered list of matched category names
        ("agent_harness", "scientific_governance", "category_3")
      - requires_pr: True if any Category 1 or 2 file is touched
      - requires_codeowners_review: True if any CODEOWNERS-owned file is touched
        (skills under .hermes/agentic_harness/skills/ require a PR but have no
        CODEOWNERS owner per .github/CODEOWNERS)
      - files_by_category: mapping from category name -> sorted file list
    """
    buckets: dict[str, list[str]] = {
        "agent_harness": [],
        "scientific_governance": [],
        "category_3": [],
    }
    requires_codeowners_review = False

    for raw_path in changed_files:
        path = _normalize_rel_path(raw_path)
        if not path:
            continue
        if SCIENTIFIC_GOVERNANCE_RE.match(path):
            buckets["scientific_governance"].append(path)
            requires_codeowners_review = True
        elif AGENT_HARNESS_RE.match(path):
            buckets["agent_harness"].append(path)
            if not SKILLS_PATH_RE.match(path):
                requires_codeowners_review = True
        else:
            buckets["category_3"].append(path)

    for key in buckets:
        buckets[key] = sorted(set(buckets[key]))

    categories = [cat for cat in ("agent_harness", "scientific_governance", "category_3") if buckets[cat]]
    requires_pr = bool(buckets["agent_harness"] or buckets["scientific_governance"])
    return {
        "categories": categories,
        "requires_pr": requires_pr,
        "requires_codeowners_review": requires_codeowners_review,
        "files_by_category": buckets,
    }


def select_cross_check_files(
    changed_files: list[str],
    classification: dict[str, Any],
    repo_root: Path | None = None,
) -> list[str]:
    """Select key repository files the reviewer should cross-check for invariant drift."""
    candidates: list[str] = [
        "AGENTS.md",
        ".github/CODEOWNERS",
        "scripts/refuse_main_push.sh",
    ]

    categories = set(classification.get("categories", []))
    norm_files = [_normalize_rel_path(f) for f in changed_files]

    if "agent_harness" in categories or any(
        f in {"scripts/refuse_main_push.sh", "scripts/enforce_coauthor.sh", "scripts/new_worktree.sh"}
        or f.startswith("tests/code/test_push_guard")
        or f.startswith("tests/code/test_profiles")
        for f in norm_files
    ):
        candidates.extend([
            "scripts/enforce_coauthor.sh",
            "scripts/check_profiles.py",
            "tests/code/test_push_guard.py",
        ])

    if "scientific_governance" in categories or any(
        f.startswith(("claims/", "scientific-governance/", "graph/", "scripts/"))
        for f in norm_files
    ):
        candidates.extend([
            "claims/schema.json",
            "scientific-governance/scientific-claim-rules/claim_contract.yaml",
            "scientific-governance/scientific-claim-rules/edge_constraints.yaml",
            "scientific-governance/scientific-claim-rules/evidence_rubric.yaml",
            "scientific-governance/scientific-claim-rules/node_schemas.yaml",
            "scientific-governance/claim-validation-harness/claim_validator.py",
        ])

    if any(f.startswith(".github/workflows/") or f == ".pr_agent.toml" for f in norm_files):
        candidates.extend([
            ".github/workflows/ci.yml",
            ".pr_agent.toml",
        ])

    seen: set[str] = set()
    result: list[str] = []
    for rel in candidates:
        if rel in seen:
            continue
        if repo_root is not None and not (repo_root / rel).exists():
            continue
        seen.add(rel)
        result.append(rel)
    return result


def parse_unified_diff(diff_text: str) -> dict[str, dict[str, set[int]]]:
    """Parse a unified git diff into valid inline-comment line numbers per file and side.

    Returns `{path: {"RIGHT": {new_line_nums...}, "LEFT": {old_line_nums...}}}`.
    """
    result: dict[str, dict[str, set[int]]] = {}
    current_path: str | None = None
    old_header_path: str | None = None
    in_hunk = False
    old_line = 0
    new_line = 0

    def _ensure_file(path: str) -> dict[str, set[int]]:
        if path not in result:
            result[path] = {"RIGHT": set(), "LEFT": set()}
        return result[path]

    for raw_line in diff_text.splitlines():
        if raw_line.startswith("diff --git "):
            current_path = None
            old_header_path = None
            in_hunk = False
            # Fallback extraction for empty/binary/rename-only file diffs
            match = re.match(r'^diff --git (?P<a>"[^"]+"|\S+) (?P<b>"[^"]+"|\S+)$', raw_line)
            if match:
                old_header_path = _unquote_diff_path(match.group("a"))
                current_path = _unquote_diff_path(match.group("b"))
            continue

        if raw_line.startswith("rename to "):
            current_path = _normalize_rel_path(raw_line[len("rename to "):].strip())
            continue

        if raw_line.startswith("--- "):
            raw_old = raw_line[4:].strip()
            if raw_old != "/dev/null":
                old_header_path = _unquote_diff_path(raw_old)
            continue

        if raw_line.startswith("+++ "):
            raw_new = raw_line[4:].strip()
            if raw_new == "/dev/null":
                # Deleted file: comments attach to the old path on the LEFT side.
                current_path = old_header_path
            else:
                current_path = _unquote_diff_path(raw_new)
            if current_path:
                _ensure_file(current_path)
            continue

        if raw_line.startswith("Binary files "):
            in_hunk = False
            continue

        hunk_match = HUNK_HEADER_RE.match(raw_line)
        if hunk_match:
            if current_path is None:
                in_hunk = False
                continue
            _ensure_file(current_path)
            old_line = int(hunk_match.group("old_start"))
            new_line = int(hunk_match.group("new_start"))
            in_hunk = True
            continue

        if not in_hunk or current_path is None:
            continue

        if raw_line.startswith("\\"):
            # "\ No newline at end of file"
            continue

        if raw_line.startswith("+"):
            result[current_path]["RIGHT"].add(new_line)
            new_line += 1
        elif raw_line.startswith("-"):
            result[current_path]["LEFT"].add(old_line)
            old_line += 1
        elif raw_line.startswith(" ") or raw_line == "":
            result[current_path]["LEFT"].add(old_line)
            result[current_path]["RIGHT"].add(new_line)
            old_line += 1
            new_line += 1
        else:
            # Unexpected non-hunk header line ends the current hunk.
            in_hunk = False

    return result


def summarize_diff_lines(diff_lines: dict[str, dict[str, set[int]]]) -> dict[str, dict[str, list[list[int]]]]:
    """Compress valid line sets into inclusive [start, end] ranges per file/side for compact JSON."""

    def _to_ranges(nums: set[int]) -> list[list[int]]:
        if not nums:
            return []
        ordered = sorted(nums)
        ranges: list[list[int]] = []
        start = prev = ordered[0]
        for n in ordered[1:]:
            if n == prev + 1:
                prev = n
            else:
                ranges.append([start, prev])
                start = prev = n
        ranges.append([start, prev])
        return ranges

    return {
        path: {
            "RIGHT": _to_ranges(sides["RIGHT"]),
            "LEFT": _to_ranges(sides["LEFT"]),
        }
        for path, sides in sorted(diff_lines.items())
    }


def find_at_handles(text: str) -> list[str]:
    """Return any GitHub @-handles found in text (empty list if clean)."""
    return AT_HANDLE_RE.findall(text)


def validate_no_at_handles(summary: str, comments: list[dict[str, Any]]) -> None:
    """Strictly reject any @-handle in the review summary or inline comments."""
    offending: list[str] = []
    for handle in find_at_handles(summary):
        offending.append(f"summary: {handle}")
    for idx, comment in enumerate(comments):
        body = comment.get("body", "")
        if isinstance(body, str):
            for handle in find_at_handles(body):
                offending.append(f"comments[{idx}]: {handle}")
    if offending:
        joined = ", ".join(offending)
        raise ValueError(
            f"Refusing review containing disallowed @-handles (AGENTS.md forbids tagging): {joined}"
        )


def build_github_review_payload(
    review_data: dict[str, Any],
    diff_lines: dict[str, dict[str, set[int]]],
    commit_id: str | None = None,
) -> dict[str, Any]:
    """Validate review JSON and build a safe GitHub Pull Request Review API payload.

    Guarantees:
      - `event` is ALWAYS `"COMMENT"` (raises ValueError if payload asks for anything else).
      - Strictly rejects any `@`-handles in summary or comments.
      - Validates each comment's `(path, side, line)` (and optional `start_line`)
        against `diff_lines`. Out-of-diff comments are cleanly appended to the
        review summary body under `### Additional findings (outside PR diff hunks)`
        instead of causing a GitHub API 422 error.

    Returns a dict with:
      - `payload`: exact JSON dict ready for `POST /repos/{owner}/{repo}/pulls/{pr}/reviews`
      - `inline_count`: int
      - `fallback_count`: int
      - `out_of_diff`: list of out-of-diff comment dicts with `reason`
    """
    if not isinstance(review_data, dict):
        raise ValueError("Review payload must be a JSON object.")

    raw_event = review_data.get("event")
    if raw_event is not None and raw_event != "COMMENT":
        raise ValueError(
            f"Refusing non-COMMENT review event {raw_event!r}; automated reviews may only use 'COMMENT'."
        )

    summary = review_data.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("Review payload must include a non-empty string 'summary'.")
    summary = summary.strip()

    raw_comments = review_data.get("comments", [])
    if raw_comments is None:
        raw_comments = []
    if not isinstance(raw_comments, list):
        raise ValueError("Review payload 'comments' must be a list.")

    normalized_comments: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_comments):
        if not isinstance(item, dict):
            raise ValueError(f"comments[{idx}] must be an object.")
        path = item.get("path")
        line = item.get("line")
        side = item.get("side", "RIGHT")
        body = item.get("body")

        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"comments[{idx}].path must be a non-empty string.")
        if isinstance(line, bool) or not isinstance(line, int) or line < 1:
            raise ValueError(f"comments[{idx}].line must be a positive integer.")
        if side not in ALLOWED_SIDES:
            raise ValueError(f"comments[{idx}].side must be 'RIGHT' or 'LEFT' (got {side!r}).")
        if not isinstance(body, str) or not body.strip():
            raise ValueError(f"comments[{idx}].body must be a non-empty string.")

        entry: dict[str, Any] = {
            "path": _normalize_rel_path(path),
            "line": line,
            "side": side,
            "body": body.strip(),
        }

        if "start_line" in item and item["start_line"] is not None:
            start_line = item["start_line"]
            start_side = item.get("start_side", side)
            if isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1:
                raise ValueError(f"comments[{idx}].start_line must be a positive integer.")
            if start_side not in ALLOWED_SIDES:
                raise ValueError(
                    f"comments[{idx}].start_side must be 'RIGHT' or 'LEFT' (got {start_side!r})."
                )
            if start_line > line:
                raise ValueError(
                    f"comments[{idx}].start_line ({start_line}) must be <= line ({line})."
                )
            if start_line < line:
                entry["start_line"] = start_line
                entry["start_side"] = start_side

        normalized_comments.append(entry)

    # Strict @-handle guard across summary and all comment bodies.
    validate_no_at_handles(summary, normalized_comments)

    inline_comments: list[dict[str, Any]] = []
    out_of_diff: list[dict[str, Any]] = []

    for entry in normalized_comments:
        path = entry["path"]
        side = entry["side"]
        line = entry["line"]
        file_sides = diff_lines.get(path)

        reason: str | None = None
        if file_sides is None:
            reason = "file not present in PR diff"
        elif line not in file_sides[side]:
            reason = f"line {line} ({side}) outside PR diff hunks"
        elif "start_line" in entry:
            start_side = entry["start_side"]
            if entry["start_line"] not in file_sides[start_side]:
                reason = f"start_line {entry['start_line']} ({start_side}) outside PR diff hunks"

        if reason is None:
            inline_comments.append(entry)
        else:
            out_of_diff.append({**entry, "reason": reason})

    final_body = summary
    if out_of_diff:
        lines = ["", "", "### Additional findings (outside PR diff hunks)", ""]
        for finding in out_of_diff:
            loc = f"`{finding['path']}:{finding['line']}` ({finding['side']})"
            body_text = finding["body"].replace("\n", "\n  ")
            lines.append(f"- **{loc}** — {body_text}")
        final_body = final_body + "\n".join(lines)

    payload: dict[str, Any] = {
        "body": final_body,
        "event": "COMMENT",
        "comments": inline_comments,
    }
    if commit_id:
        payload["commit_id"] = commit_id

    return {
        "payload": payload,
        "inline_count": len(inline_comments),
        "fallback_count": len(out_of_diff),
        "out_of_diff": out_of_diff,
    }


def _run_gh(args: list[str], stdin_text: str | None = None) -> str:
    """Execute a `gh` CLI command and return stdout, raising RuntimeError on failure."""
    res = subprocess.run(
        ["gh", *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"gh {' '.join(args)} failed (exit {res.returncode}): {res.stderr.strip() or res.stdout.strip()}"
        )
    return res.stdout


def fetch_pr_context(
    pr_number: int,
    repo: str = DEFAULT_REPO,
    repo_root: Path | None = REPO_ROOT,
) -> dict[str, Any]:
    """Fetch PR metadata, diff, category classification, and cross-check files via `gh`."""
    meta_raw = _run_gh([
        "pr", "view", str(pr_number),
        "--repo", repo,
        "--json",
        "number,title,body,state,author,baseRefName,headRefName,headRefOid,url,files,labels,isDraft",
    ])
    meta = json.loads(meta_raw)
    diff_text = _run_gh(["pr", "diff", str(pr_number), "--repo", repo])

    changed_files = [f["path"] for f in meta.get("files", []) if isinstance(f, dict) and f.get("path")]
    classification = classify_pr_categories(changed_files)
    cross_check = select_cross_check_files(changed_files, classification, repo_root=repo_root)
    diff_lines = parse_unified_diff(diff_text)

    return {
        "repo": repo,
        "pr": {
            "number": meta.get("number", pr_number),
            "title": meta.get("title", ""),
            "body": meta.get("body", ""),
            "state": meta.get("state", ""),
            "is_draft": bool(meta.get("isDraft", False)),
            "author": (meta.get("author") or {}).get("login", ""),
            "base_ref": meta.get("baseRefName", ""),
            "head_ref": meta.get("headRefName", ""),
            "head_sha": meta.get("headRefOid", ""),
            "url": meta.get("url", ""),
            "labels": [lbl["name"] for lbl in meta.get("labels", []) if isinstance(lbl, dict) and lbl.get("name")],
        },
        "classification": classification,
        "changed_files": meta.get("files", []),
        "cross_check_files": cross_check,
        "commentable_lines": summarize_diff_lines(diff_lines),
        "diff": diff_text,
    }


def format_context_markdown(ctx: dict[str, Any]) -> str:
    """Render fetched PR context as readable Markdown."""
    pr = ctx["pr"]
    cls = ctx["classification"]
    lines = [
        f"# PR #{pr['number']}: {pr['title']}",
        "",
        f"- **URL:** {pr['url']}",
        f"- **State:** {pr['state']} (`{pr['head_ref']}` -> `{pr['base_ref']}`, head `{pr['head_sha'][:12]}`)",
        f"- **Categories:** {', '.join(cls['categories']) or 'none'} "
        f"(requires_pr={cls['requires_pr']}, requires_codeowners_review={cls['requires_codeowners_review']})",
        f"- **Cross-check files:** {', '.join(f'`{p}`' for p in ctx['cross_check_files'])}",
        "",
        "## Changed files",
        "",
    ]
    for f in ctx["changed_files"]:
        lines.append(
            f"- `{f['path']}` ({f.get('changeType', 'MODIFIED')}: +{f.get('additions', 0)} / -{f.get('deletions', 0)})"
        )
    if pr.get("body"):
        lines.extend(["", "## PR Description", "", pr["body"]])
    lines.extend(["", "## Diff", "", "```diff", ctx["diff"].rstrip("\n"), "```", ""])
    return "\n".join(lines)


def cmd_fetch(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve() if args.repo_root else REPO_ROOT
    ctx = fetch_pr_context(args.pr, repo=args.repo, repo_root=repo_root)
    if args.format == "markdown":
        output_text = format_context_markdown(ctx)
    else:
        output_text = json.dumps(ctx, indent=2) + "\n"

    if args.output:
        Path(args.output).write_text(output_text, encoding="utf-8")
    else:
        sys.stdout.write(output_text)
    return 0


def cmd_post(args: argparse.Namespace) -> int:
    if args.review_json == "-":
        raw_review = sys.stdin.read()
    else:
        raw_review = Path(args.review_json).read_text(encoding="utf-8")

    try:
        review_data = json.loads(raw_review)
    except json.JSONDecodeError as exc:
        print(f"ERROR: invalid review JSON: {exc}", file=sys.stderr)
        return 2

    if args.diff_file:
        diff_text = Path(args.diff_file).read_text(encoding="utf-8")
    else:
        diff_text = _run_gh(["pr", "diff", str(args.pr), "--repo", args.repo])

    commit_id = args.commit_id
    if not commit_id and not args.dry_run:
        meta_raw = _run_gh(["pr", "view", str(args.pr), "--repo", args.repo, "--json", "headRefOid"])
        commit_id = json.loads(meta_raw).get("headRefOid") or None

    diff_lines = parse_unified_diff(diff_text)
    try:
        built = build_github_review_payload(review_data, diff_lines, commit_id=commit_id)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        out = {
            "dry_run": True,
            "repo": args.repo,
            "pr": args.pr,
            "inline_count": built["inline_count"],
            "fallback_count": built["fallback_count"],
            "out_of_diff": built["out_of_diff"],
            "payload": built["payload"],
        }
        sys.stdout.write(json.dumps(out, indent=2) + "\n")
        return 0

    response_raw = _run_gh(
        [
            "api",
            "--method", "POST",
            f"repos/{args.repo}/pulls/{args.pr}/reviews",
            "--input", "-",
        ],
        stdin_text=json.dumps(built["payload"]),
    )
    response = json.loads(response_raw)
    out = {
        "dry_run": False,
        "repo": args.repo,
        "pr": args.pr,
        "review_id": response.get("id"),
        "review_url": response.get("html_url"),
        "state": response.get("state"),
        "inline_count": built["inline_count"],
        "fallback_count": built["fallback_count"],
        "out_of_diff": built["out_of_diff"],
    }
    sys.stdout.write(json.dumps(out, indent=2) + "\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch PR context or post validated native inline GitHub review threads."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch PR metadata, diff, category classification, and cross-check files.")
    p_fetch.add_argument("--pr", type=int, required=True, help="Pull request number.")
    p_fetch.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub repo owner/name (default: {DEFAULT_REPO}).")
    p_fetch.add_argument("--repo-root", default=None, help="Local repo root for checking cross-check file existence.")
    p_fetch.add_argument("--format", choices=["json", "markdown"], default="json", help="Output format (default: json).")
    p_fetch.add_argument("--output", default=None, help="Optional file path to write output instead of stdout.")
    p_fetch.set_defaults(func=cmd_fetch)

    p_post = sub.add_parser("post", help="Validate review JSON and post native GitHub inline review threads.")
    p_post.add_argument("--pr", type=int, required=True, help="Pull request number.")
    p_post.add_argument("--review-json", required=True, help="Path to structured review JSON file (or '-' for stdin).")
    p_post.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub repo owner/name (default: {DEFAULT_REPO}).")
    p_post.add_argument("--commit-id", default=None, help="Optional PR head SHA to attach inline comments to.")
    p_post.add_argument("--diff-file", default=None, help="Optional local unified diff file (skips `gh pr diff`).")
    p_post.add_argument("--dry-run", action="store_true", help="Validate and print payload without posting to GitHub.")
    p_post.set_defaults(func=cmd_post)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
