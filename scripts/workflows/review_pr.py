"""Antigravity `run_workflow` script: local on-demand full-repo PR reviewer.

Works on pull requests opened by BOTH Hermes and Antigravity (or humans).
Runs strictly read-only against the local checkout, checks nf1-swarm invariants
across the full repository, and posts native GitHub inline review threads via
`scripts/review_pr.py post` using `event: "COMMENT"` only (never approves or merges).

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/review_pr.py",
        Description="Review PR #190 with full-repo context",
        Args={
            "pr": 190,
            "post": True,
            "dry_run": False,
        },
    )
"""
import json
import subprocess
import tempfile
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
REVIEW_CLI = REPO / "scripts" / "review_pr.py"

if "pr" not in args or args["pr"] is None:
    raise ValueError("Missing required workflow argument: pr (integer pull request number)")

PR_NUMBER = int(args["pr"])
POST = bool(args.get("post", True))
DRY_RUN = bool(args.get("dry_run", False))
REPO_SLUG = str(args.get("repo", "gwaybio/nf1-swarm"))


def run_review_cli(*cli_args: str) -> dict:
    cmd = ["uv", "run", "python", str(REVIEW_CLI), *cli_args]
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "verdict": {
            "type": "string",
            "enum": ["no_major_issues", "needs_attention", "changes_recommended"],
        },
        "comments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "line": {"type": "integer"},
                    "side": {"type": "string", "enum": ["RIGHT", "LEFT"]},
                    "body": {"type": "string"},
                },
                "required": ["path", "line", "side", "body"],
            },
        },
    },
    "required": ["summary", "verdict", "comments"],
}


phase(f"Fetch PR #{PR_NUMBER}")
ctx = run_review_cli("fetch", "--pr", str(PR_NUMBER), "--repo", REPO_SLUG, "--repo-root", str(REPO))
pr = ctx["pr"]
cls = ctx["classification"]
changed_paths = [f["path"] for f in ctx["changed_files"]]
cross_check_files = ctx["cross_check_files"]
categories_text = ", ".join(cls.get("categories", [])) or "none"
log(f"Fetched PR #{PR_NUMBER} ({pr['title']}) — categories: {categories_text}, {len(changed_paths)} changed files")

with tempfile.TemporaryDirectory(prefix=f"nf1_pr_review_{PR_NUMBER}_") as tmp_dir:
    tmp_path = Path(tmp_dir)
    ctx_file = tmp_path / f"pr_{PR_NUMBER}_context.json"
    diff_file = tmp_path / f"pr_{PR_NUMBER}.diff"
    review_file = tmp_path / f"pr_{PR_NUMBER}_review.json"

    ctx_file.write_text(json.dumps(ctx, indent=2), encoding="utf-8")
    diff_file.write_text(ctx["diff"], encoding="utf-8")

    changed_list = "\n".join(f"  - `{p}`" for p in changed_paths) or "  - (none)"
    cross_check_list = "\n".join(f"  - `{p}`" for p in cross_check_files) or "  - (none)"

    harness_note = ""
    if "agent_harness" in cls.get("categories", []) or any(
        p == "AGENTS.md" or p.startswith((".hermes/", ".agents/")) for p in changed_paths
    ):
        harness_note = (
            f"\n   - **Agent harness changed:** Run `uv run pytest tests/code/test_harness_integrity.py "
            f"tests/code/test_profiles_tracked.py -q` and note in `summary` whether the A/B behavioral eval "
            f"(`scripts/workflows/eval_harness.py` with `base_ref=\"origin/{pr['base_ref']}\"`, "
            f"`head_ref=\"origin/{pr['head_ref']}\"`, `pr_number={PR_NUMBER}`) has been run."
        )

    reviewer_prompt = f"""You are a read-only senior code & governance reviewer for `gwaybio/nf1-swarm`.

Task: Perform a thorough, high-signal review of Pull Request #{PR_NUMBER}: "{pr['title']}"
URL: {pr['url']}
Branch: `{pr['head_ref']}` -> `{pr['base_ref']}` (head SHA `{pr['head_sha']}`)
PR Categories: {categories_text} (requires_pr={cls['requires_pr']}, requires_codeowners_review={cls['requires_codeowners_review']})

Changed files:
{changed_list}

Key cross-check files in `{REPO}`:
{cross_check_list}

Full fetched PR context JSON (includes PR description, full diff, and valid commentable line ranges per file/side):
`{ctx_file}`
Raw unified diff:
`{diff_file}`

STRICT RULES:
1. READ-ONLY ONLY: Do NOT edit, create, or delete any repository files. Do NOT switch git branches, commit, push, merge, or approve the PR.
2. Read `{ctx_file}` (or `{diff_file}`) AND inspect the relevant cross-check files and any referenced files in `{REPO}` to catch subtle bugs, broken assumptions, or cross-file invariant drift.
3. You may run targeted read-only verification commands if helpful (e.g., `uv run pytest tests/code/ -q`, `git log`, `git show`), never modifying the working tree.
4. Check nf1-swarm invariants:
   - Category 1 (Agent Harness) / Category 2 (Scientific Governance) / Category 3 boundaries match `AGENTS.md`, `.github/CODEOWNERS`, and `scripts/refuse_main_push.sh`.
   - Rules, schemas, validators, and tests stay in sync (`claim_contract.yaml`, `claims/schema.json`, `claim_validator.py`, `tests/`).
   - Python commands use `uv run python` / `uv run pytest` (never bare `python3`).
   - Worktree/bot identity rules are preserved (never edit shared checkout, never `git config user.name/email`, never `--no-verify` or force-push to `main`).
   - No hardcoded `NEO4J_PASSWORD` or secrets, and no fallback password defaults.
   - Zero `@`-handles emitted anywhere in generated GitHub output or scripts.{harness_note}
5. Focus on real bugs, security risks, edge cases, and invariant drift. Skip trivial style nitpicks.
6. NEVER include any `@`-handles anywhere in `summary` or `comments` (do not tag people or agents; if mentioning a Python decorator, write e.g. "dataclass decorator" without `@`).
7. Start `summary` with `[Antigravity Reviewer] PR #{PR_NUMBER} Review:` and include a concise verdict + bulleted overview.
8. For each inline comment in `comments`:
   - `path`: exact repo-relative path from the PR diff.
   - `line`: positive integer line number inside the diff hunk (check `commentable_lines` in `{ctx_file}`).
   - `side`: `"RIGHT"` for added/context lines in the new file, `"LEFT"` for deleted lines in the old file.
   - `body`: concise, concrete finding and suggested fix (zero `@`-handles).

Return the exact JSON matching the schema via `finish`."""

    phase(f"Review PR #{PR_NUMBER}")
    review_out = await agent(
        reviewer_prompt,
        schema=REVIEW_SCHEMA,
        role=f"PR Reviewer #{PR_NUMBER}",
        workspace="inherit",
    )

    payload_input = {
        "summary": review_out["summary"],
        "event": "COMMENT",
        "comments": review_out.get("comments", []),
    }
    review_file.write_text(json.dumps(payload_input, indent=2), encoding="utf-8")

    effective_dry_run = DRY_RUN or (not POST)
    phase(f"{'Validate (dry-run)' if effective_dry_run else 'Post review'} PR #{PR_NUMBER}")
    post_args = [
        "post",
        "--pr", str(PR_NUMBER),
        "--repo", REPO_SLUG,
        "--commit-id", pr["head_sha"],
        "--diff-file", str(diff_file),
        "--review-json", str(review_file),
    ]
    if effective_dry_run:
        post_args.append("--dry-run")

    post_res = run_review_cli(*post_args)

    result = {
        "pr_number": PR_NUMBER,
        "pr_url": pr["url"],
        "head_sha": pr["head_sha"],
        "categories": cls.get("categories", []),
        "verdict": review_out["verdict"],
        "dry_run": effective_dry_run,
        "inline_count": post_res.get("inline_count", 0),
        "fallback_count": post_res.get("fallback_count", 0),
        "review_url": post_res.get("review_url"),
        "post_result": post_res,
    }

print(json.dumps(result, indent=2))
