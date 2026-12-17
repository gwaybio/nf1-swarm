"""Offline unit tests for scripts/review_pr.py and PR-Agent config/workflow hygiene."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import review_pr  # noqa: E402


SAMPLE_DIFF = """\
diff --git a/scripts/example.py b/scripts/example.py
index 1111111..2222222 100644
--- a/scripts/example.py
+++ b/scripts/example.py
@@ -10,5 +10,7 @@ def greet(name: str) -> str:
     cleaned = name.strip()
-    return f"hi {cleaned}"
+    if not cleaned:
+        return "hi"
+    return f"hello {cleaned}"
     # trailing context
@@ -30,2 +32,3 @@ def done() -> bool:
     return True
+    # added line 33
diff --git a/scripts/new_file.py b/scripts/new_file.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/scripts/new_file.py
@@ -0,0 +1,3 @@
+def added() -> int:
+    return 42
+
\\ No newline at end of file
diff --git a/scripts/deleted.py b/scripts/deleted.py
deleted file mode 100644
index 4444444..0000000
--- a/scripts/deleted.py
+++ /dev/null
@@ -1,2 +0,0 @@
-old_line_1 = 1
-old_line_2 = 2
diff --git a/assets/logo.png b/assets/logo.png
new file mode 100644
Binary files /dev/null and b/assets/logo.png differ
"""


class TestClassifyPrCategories:
    def test_agent_harness_files(self) -> None:
        res = review_pr.classify_pr_categories([
            "AGENTS.md",
            ".agents/rules/hermes-personas.md",
            ".hermes/profiles/milo/SOUL.md",
        ])
        assert res["categories"] == ["agent_harness"]
        assert res["requires_pr"] is True
        assert res["requires_codeowners_review"] is True
        assert len(res["files_by_category"]["agent_harness"]) == 3

    def test_skills_only_requires_pr_but_not_codeowners(self) -> None:
        res = review_pr.classify_pr_categories([
            ".hermes/agentic_harness/skills/agent_skills/milo/custom/SKILL.md",
        ])
        assert res["categories"] == ["agent_harness"]
        assert res["requires_pr"] is True
        assert res["requires_codeowners_review"] is False

    def test_scientific_governance_files(self) -> None:
        res = review_pr.classify_pr_categories([
            "claims/schema.json",
            "DESIGN.md",
            ".github/CODEOWNERS",
            "scientific-governance/scientific-claim-rules/claim_contract.yaml",
            "scientific-governance/claim-validation-harness/claim_validator.py",
            "scientific-governance/approved-graph-snapshots/v1.json",
        ])
        assert res["categories"] == ["scientific_governance"]
        assert res["requires_pr"] is True
        assert res["requires_codeowners_review"] is True
        assert len(res["files_by_category"]["scientific_governance"]) == 6

    def test_category_3_files_including_required_graph_assertions(self) -> None:
        res = review_pr.classify_pr_categories([
            "scripts/review_pr.py",
            ".github/workflows/pr-agent.yml",
            ".pr_agent.toml",
            "scientific-governance/required-graph-assertions/claim_tables/core.csv",
            "tests/code/test_review_pr.py",
        ])
        assert res["categories"] == ["category_3"]
        assert res["requires_pr"] is False
        assert res["requires_codeowners_review"] is False

    def test_mixed_pr_spans_all_three_categories(self) -> None:
        res = review_pr.classify_pr_categories([
            "AGENTS.md",
            ".github/CODEOWNERS",
            "scripts/refuse_main_push.sh",
            "tests/code/test_push_guard.py",
        ])
        assert res["categories"] == ["agent_harness", "scientific_governance", "category_3"]
        assert res["requires_pr"] is True
        assert res["requires_codeowners_review"] is True


class TestCrossCheckFiles:
    def test_cross_check_includes_core_and_governance_files(self) -> None:
        changed = ["claims/schema.json"]
        cls = review_pr.classify_pr_categories(changed)
        files = review_pr.select_cross_check_files(changed, cls, repo_root=REPO_ROOT)
        assert "AGENTS.md" in files
        assert ".github/CODEOWNERS" in files
        assert "scripts/refuse_main_push.sh" in files
        assert "claims/schema.json" in files
        assert "scientific-governance/scientific-claim-rules/claim_contract.yaml" in files
        assert "scientific-governance/claim-validation-harness/claim_validator.py" in files


class TestParseUnifiedDiff:
    def test_parses_right_and_left_lines_across_hunks(self) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        assert "scripts/example.py" in diff_lines
        ex = diff_lines["scripts/example.py"]
        # First hunk: old 10 (ctx), 11 (del), 12 (ctx); new 10 (ctx), 11-13 (add), 14 (ctx)
        # Second hunk: old 30 (ctx); new 32 (ctx), 33 (add)
        assert {10, 11, 12, 13, 14, 32, 33}.issubset(ex["RIGHT"])
        assert 20 not in ex["RIGHT"]
        assert {10, 11, 12, 30}.issubset(ex["LEFT"])
        assert 13 not in ex["LEFT"]

    def test_added_and_deleted_and_binary_files(self) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        assert diff_lines["scripts/new_file.py"]["RIGHT"] == {1, 2, 3}
        assert diff_lines["scripts/new_file.py"]["LEFT"] == set()
        assert diff_lines["scripts/deleted.py"]["LEFT"] == {1, 2}
        assert diff_lines["scripts/deleted.py"]["RIGHT"] == set()
        assert diff_lines.get("assets/logo.png", {"RIGHT": set(), "LEFT": set()}) == {
            "RIGHT": set(),
            "LEFT": set(),
        }

    def test_summarize_diff_lines_ranges(self) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        summary = review_pr.summarize_diff_lines(diff_lines)
        assert summary["scripts/new_file.py"]["RIGHT"] == [[1, 3]]
        assert summary["scripts/example.py"]["RIGHT"] == [[10, 14], [32, 33]]


class TestAtHandleValidation:
    @pytest.mark.parametrize(
        "bad_text",
        [
            "Please check with @gwaybio before merging.",
            "Routing to @milo for follow-up.",
            "Ping (@org/reviewers) on this line.",
            "Backticked `@dirk` still counts.",
        ],
    )
    def test_rejects_at_handles_in_summary_or_comments(self, bad_text: str) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        with pytest.raises(ValueError, match="disallowed @-handles"):
            review_pr.build_github_review_payload(
                {"summary": bad_text, "comments": []},
                diff_lines,
            )
        with pytest.raises(ValueError, match="disallowed @-handles"):
            review_pr.build_github_review_payload(
                {
                    "summary": "Clean summary",
                    "comments": [
                        {"path": "scripts/example.py", "line": 12, "side": "RIGHT", "body": bad_text}
                    ],
                },
                diff_lines,
            )

    def test_allows_emails_and_action_refs(self) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        built = review_pr.build_github_review_payload(
            {
                "summary": "Verified Co-authored-by Gregory Way <gregory.way@gmail.com> and actions/checkout@v7.",
                "comments": [
                    {
                        "path": "scripts/example.py",
                        "line": 12,
                        "side": "RIGHT",
                        "body": "Commit identity milo@nf1-swarm.bot looks correct.",
                    }
                ],
            },
            diff_lines,
        )
        assert built["inline_count"] == 1
        assert built["fallback_count"] == 0


class TestEventAndRouting:
    @pytest.mark.parametrize("bad_event", ["APPROVE", "REQUEST_CHANGES", "MERGE", ""])
    def test_rejects_non_comment_events(self, bad_event: str) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        with pytest.raises(ValueError, match="non-COMMENT"):
            review_pr.build_github_review_payload(
                {"summary": "Looks good", "event": bad_event, "comments": []},
                diff_lines,
            )

    def test_forces_event_comment_when_omitted(self) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        built = review_pr.build_github_review_payload(
            {"summary": "Clean review", "comments": []},
            diff_lines,
            commit_id="abc1234",
        )
        assert built["payload"]["event"] == "COMMENT"
        assert built["payload"]["commit_id"] == "abc1234"

    def test_routes_in_diff_inline_and_out_of_diff_to_summary(self) -> None:
        diff_lines = review_pr.parse_unified_diff(SAMPLE_DIFF)
        built = review_pr.build_github_review_payload(
            {
                "summary": "[Antigravity Reviewer] PR #190 Review: 2 findings.",
                "comments": [
                    {
                        "path": "scripts/example.py",
                        "line": 12,
                        "side": "RIGHT",
                        "body": "In-diff added line finding.",
                    },
                    {
                        "path": "scripts/deleted.py",
                        "line": 1,
                        "side": "LEFT",
                        "body": "In-diff deleted line finding.",
                    },
                    {
                        "path": "scripts/example.py",
                        "line": 99,
                        "side": "RIGHT",
                        "body": "Line outside hunk context.",
                    },
                    {
                        "path": "scripts/untouched.py",
                        "line": 5,
                        "side": "RIGHT",
                        "body": "Cross-file drift in untouched file.",
                    },
                ],
            },
            diff_lines,
        )
        assert built["inline_count"] == 2
        assert built["fallback_count"] == 2
        assert len(built["payload"]["comments"]) == 2
        assert built["payload"]["comments"][0]["path"] == "scripts/example.py"
        assert built["payload"]["comments"][1]["side"] == "LEFT"

        body = built["payload"]["body"]
        assert "### Additional findings (outside PR diff hunks)" in body
        assert "`scripts/example.py:99` (RIGHT)" in body
        assert "`scripts/untouched.py:5` (RIGHT)" in body

    def test_cli_post_dry_run_offline(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        diff_path = tmp_path / "pr.diff"
        diff_path.write_text(SAMPLE_DIFF, encoding="utf-8")

        review_path = tmp_path / "review.json"
        review_path.write_text(
            json.dumps({
                "summary": "[Antigravity Reviewer] Dry-run summary.",
                "comments": [
                    {
                        "path": "scripts/new_file.py",
                        "line": 2,
                        "side": "RIGHT",
                        "body": "Valid inline line.",
                    },
                    {
                        "path": "scripts/new_file.py",
                        "line": 50,
                        "side": "RIGHT",
                        "body": "Out-of-hunk fallback.",
                    },
                ],
            }),
            encoding="utf-8",
        )

        rc = review_pr.main([
            "post",
            "--pr", "190",
            "--review-json", str(review_path),
            "--diff-file", str(diff_path),
            "--commit-id", "deadbeef",
            "--dry-run",
        ])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["dry_run"] is True
        assert out["inline_count"] == 1
        assert out["fallback_count"] == 1
        assert out["payload"]["event"] == "COMMENT"
        assert out["payload"]["commit_id"] == "deadbeef"
        assert len(out["payload"]["comments"]) == 1
        assert "Out-of-hunk fallback." in out["payload"]["body"]


def _eval_gha_job_if(expr: str, github_ctx: dict) -> bool:
    """Evaluate the workflow job `if:` expression against a mock `github` context."""
    import re
    from types import SimpleNamespace

    def _to_ns(obj):
        if isinstance(obj, dict):
            return SimpleNamespace(**{k: _to_ns(v) for k, v in obj.items()})
        return obj

    py_expr = expr
    py_expr = re.sub(r"&&", " and ", py_expr)
    py_expr = re.sub(r"\|\|", " or ", py_expr)
    # Replace unary `!` (not `!=`) with Python `not `
    py_expr = re.sub(r"!(?!=)", " not ", py_expr)

    def starts_with(text: str, prefix: str) -> bool:
        return str(text).startswith(str(prefix))

    return bool(
        eval(  # noqa: S307
            py_expr,
            {"__builtins__": {}},
            {"github": _to_ns(github_ctx), "startsWith": starts_with},
        )
    )


class TestPrAgentConfigAndWorkflow:
    def test_pr_agent_toml_is_valid_and_disables_auto_push(self) -> None:
        cfg_path = REPO_ROOT / ".pr_agent.toml"
        raw = cfg_path.read_text(encoding="utf-8")
        data = tomllib.loads(raw)
        gha = data["github_action_config"]
        assert gha["pr_actions"] == ["opened", "ready_for_review", "labeled"]
        assert "synchronize" not in gha["pr_actions"]
        assert "reopened" not in gha["pr_actions"]
        assert gha["auto_review"] is True
        assert gha["handle_push_trigger"] is False
        assert gha["auto_describe"] is False
        assert gha["auto_improve"] is False
        assert "extra_instructions" in data["pr_reviewer"]
        assert "sensitive_paths" not in data["pr_reviewer"]
        for line in raw.splitlines():
            if line.lstrip().startswith("#"):
                assert not review_pr.find_at_handles(line), f"Disallowed @-handle in comment: {line}"

    def test_pr_agent_workflow_auto_review_on_open_and_guarded(self) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "pr-agent.yml"
        raw = wf_path.read_text(encoding="utf-8")
        wf = yaml.safe_load(raw)
        # PyYAML parses top-level `on:` as boolean True in YAML 1.1
        triggers = wf.get("on", wf.get(True))
        assert set(triggers.keys()) == {"issue_comment", "pull_request"}
        assert triggers["issue_comment"]["types"] == ["created"]
        pr_types = triggers["pull_request"]["types"]
        assert pr_types == ["opened", "ready_for_review", "labeled"]
        assert "synchronize" not in pr_types
        assert "reopened" not in pr_types
        assert "pull_request_target" not in triggers

        job = wf["jobs"]["pr_agent"]
        cond = job["if"]
        assert "github.event.sender.type != 'Bot'" in cond
        assert "author_association == 'OWNER'" in cond
        assert "author_association == 'MEMBER'" in cond
        assert "author_association == 'COLLABORATOR'" in cond
        assert "github.event.issue.pull_request" in cond
        assert "!github.event.pull_request.draft" in cond
        assert "github.event.action == 'opened'" in cond
        assert "github.event.action == 'ready_for_review'" in cond
        assert "github.event.action == 'labeled'" in cond
        assert "github.event.label.name == 'review'" in cond
        assert "github.event.pull_request.head.repo.full_name == github.repository" in cond
        assert "concurrency" in wf
        assert wf["permissions"] == {
            "contents": "read",
            "issues": "write",
            "pull-requests": "write",
        }
        provider_step = next(s for s in job["steps"] if s.get("id") == "provider")
        assert "gemini/gemini-3.5-pro" not in provider_step["run"]
        assert 'model=gemini/gemini-3.8-flash' in provider_step["run"]
        assert 'fallback=["gemini/gemini-3.5-flash-lite"]' in provider_step["run"]

        pragent_step = next(s for s in job["steps"] if s.get("id") == "pragent")
        pragent_env = pragent_step["env"]
        assert json.loads(pragent_env["github_action_config.pr_actions"]) == [
            "opened",
            "ready_for_review",
            "labeled",
        ]
        assert pragent_env["github_action_config.auto_review"] == "true"
        assert pragent_env["github_action_config.auto_describe"] == "false"
        assert pragent_env["github_action_config.auto_improve"] == "false"
        assert pragent_env["github_action_config.handle_push_trigger"] == "false"

        # Verify no @-handles appear in YAML comments
        for line in raw.splitlines():
            if line.lstrip().startswith("#"):
                assert not review_pr.find_at_handles(line), f"Disallowed @-handle in comment: {line}"

    @pytest.mark.parametrize(
        ("ctx", "expected"),
        [
            # Non-draft, same-repo opened / ready_for_review -> auto-run
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "opened",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                True,
            ),
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "ready_for_review",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                True,
            ),
            # Draft same-repo opened / ready_for_review -> blocked
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "opened",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": True,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "ready_for_review",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": True,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            # Fork PRs -> blocked across all pull_request actions
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "opened",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "someone/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "ready_for_review",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "someone/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "labeled",
                        "label": {"name": "review"},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "someone/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            # Same-repo labeled with review vs other label
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "labeled",
                        "label": {"name": "review"},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                True,
            ),
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "labeled",
                        "label": {"name": "bug"},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            # Push / synchronize / reopened -> blocked
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "User"},
                        "action": "synchronize",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            # Bot sender -> always blocked
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "pull_request",
                    "event": {
                        "sender": {"type": "Bot"},
                        "action": "opened",
                        "label": {"name": ""},
                        "pull_request": {
                            "draft": False,
                            "head": {"repo": {"full_name": "gwaybio/nf1-swarm"}},
                        },
                    },
                },
                False,
            ),
            # On-demand PR slash comments by authorized vs unauthorized users
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "issue_comment",
                    "event": {
                        "sender": {"type": "User"},
                        "issue": {"pull_request": {"url": "https://api.github.com/repos/gwaybio/nf1-swarm/pulls/1"}},
                        "comment": {"author_association": "OWNER", "body": "/review"},
                    },
                },
                True,
            ),
            (
                {
                    "repository": "gwaybio/nf1-swarm",
                    "event_name": "issue_comment",
                    "event": {
                        "sender": {"type": "User"},
                        "issue": {"pull_request": {"url": "https://api.github.com/repos/gwaybio/nf1-swarm/pulls/1"}},
                        "comment": {"author_association": "NONE", "body": "/review"},
                    },
                },
                False,
            ),
        ],
    )
    def test_pr_agent_workflow_if_guard_semantics(self, ctx: dict, expected: bool) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "pr-agent.yml"
        wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        cond = wf["jobs"]["pr_agent"]["if"]
        assert _eval_gha_job_if(cond, ctx) is expected
