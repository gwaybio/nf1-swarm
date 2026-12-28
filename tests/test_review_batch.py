"""The review gate checks coverage, never the correctness of scientific judgments."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import check_review_batch as gate  # noqa: E402
from scripts.workflows.paper_runner import PaperRunnerConfig, process_one_paper  # noqa: E402

GATE = REPO_ROOT / "scripts" / "check_review_batch.py"


def run(review):
    return subprocess.run(
        [sys.executable, str(GATE), "A", "B"], input=review,
        capture_output=True, text=True, check=False,
    )


A = {"id": "A", "decision": "accept", "reason": "Assessor matches the source"}
B = {"id": "B", "decision": "reject", "reason": "Swapped groups"}


def test_accounted_for_not_all_accepted():
    assert run(json.dumps([B, A])).returncode == 0


@pytest.mark.parametrize("rows", [[A], [A, A], [A, B, B], [A, B, dict(B, id="C")],
                                  [A, dict(B, decision="hold")], [A, dict(B, reason=" ")],
                                  [A, dict(B, decision="done")], [A, {}], [A, None]])
def test_block_incomplete_or_ambiguous(rows):
    assert run(json.dumps(rows)).returncode != 0


def test_reject_malformed_and_duplicate_keys():
    assert run("exit 0").returncode != 0
    assert run(json.dumps([A, B]).replace('"id": "B"', '"id":"A","id":"B"')).returncode != 0


def test_report_all_unsettled_ids_for_targeted_retry():
    result = run(json.dumps([dict(A, decision="hold")]))
    assert result.returncode != 0
    assert "held: ['A']" in result.stderr
    assert "missing: ['B']" in result.stderr


def test_archie_partition_must_be_exact():
    ids = ["A", "B"]
    gate.check_partition(ids, ["A"], [], ["B"])
    for groups in [([], [], []), (["A", "B"], ["B"], []), (["A"], [], ["X"])]:
        with pytest.raises(ValueError):
            gate.check_partition(ids, *groups)


HOLD_B = dict(B, decision="hold")
OK = {"status": "ok", "dispositions": [A, B], "accepted_ids": ["C1"], "rejected_ids": ["R2"], "commit_sha": "abc1234"}
MIXED = {**OK, "status": "blocked", "dispositions": [A, HOLD_B], "rejected_ids": []}


@pytest.mark.parametrize(("response", "retry", "valid"), [
    (OK, [], True),
    (MIXED, ["B"], True),
    ({**MIXED, "status": "ok"}, ["B"], False),
    ({**MIXED, "dispositions": [A]}, ["B"], False),
    ({**OK, "status": "blocked"}, ["A", "B"], False),
    ({**OK, "accepted_ids": []}, ["A", "B"], False),
    ({**OK, "rejected_ids": ["C1"]}, ["A", "B"], False),
    ({**OK, "commit_sha": "not a sha"}, ["A", "B"], False),
    ({**OK, "dispositions": [A, A]}, ["A", "B"], False),
    ({"status": "blocked"}, ["A", "B"], False),
    ({**MIXED, "dispositions": [dict(A, decision="hold"), HOLD_B], "accepted_ids": [], "commit_sha": ""}, ["A", "B"], True),
])
def test_rey_reports_ids_to_retry(response, retry, valid):
    ids, problem = gate.review_rey(["A", "B"], response)
    assert ids == retry
    assert (problem is None) == valid


def process_paper(
    rey,
    archie=None,
    otto_status="ok",
    dirk_status="ok",
    *,
    auto_queue_questions=False,
    open_questions=None,
    captured_prompts=None,
    captured_comments=None,
):
    """Run the real importable per-paper workflow function with stub agents and no side effects."""
    async def agent(prompt, role, **_kwargs):
        stage = role.split()[0]
        if captured_prompts is not None:
            captured_prompts[stage] = prompt
        if stage == "Dirk":
            out = {
                "status": dirk_status,
                "commit_sha": "abc1234",
                "summary": "",
                "primary_pending_ids": ["A", "B"],
                "needs_archie": archie is not None,
            }
            if open_questions is not None:
                out["open_questions"] = open_questions
            return out
        if stage == "Otto":
            return {"status": otto_status, "commit_sha": "abc1234", "summary": ""}
        if stage == "Archie":
            return archie
        if isinstance(rey, Exception):
            raise rey
        return {"summary": "", **rey}

    cfg = PaperRunnerConfig(
        repo=GATE.parents[1],
        include_archie=True,
        auto_queue_questions=auto_queue_questions,
    )
    item = {"issue_number": 0, "pmid": "1", "title": "", "paper_type": "", "local_pdf": "x"}

    def _capture_comment(issue_num, agent_name, body):
        if captured_comments is not None:
            captured_comments[agent_name] = body

    return asyncio.run(
        process_one_paper(item, cfg=cfg, agent=agent, gate=gate, post_issue_comment=_capture_comment)
    )


PARTIAL_ARCHIE = {"status": "blocked", "supported_ids": ["A"], "contradicted_ids": [], "blocked_ids": ["B"], "summary": ""}
ONLY_A = {**OK, "dispositions": [A], "rejected_ids": []}


@pytest.mark.parametrize(("kwargs", "status", "held"), [
    ({"rey": OK}, "completed_through_rey", None),
    ({"rey": MIXED}, "rey_blocked", ["B"]),
    ({"rey": {**MIXED, "dispositions": [A]}}, "error:ValueError", ["B"]),
    ({"rey": {"status": "blocked"}}, "error:ValueError", ["A", "B"]),
    ({"rey": RuntimeError("agent died")}, "error:RuntimeError", ["A", "B"]),
    ({"rey": OK, "dirk_status": "blocked"}, "dirk_blocked", ["A", "B"]),
    ({"rey": OK, "otto_status": "blocked"}, "otto_blocked", ["A", "B"]),
    ({"rey": ONLY_A, "archie": PARTIAL_ARCHIE}, "partial_rey_with_archie_held", ["B"]),
    ({"rey": {**ONLY_A, "status": "blocked", "dispositions": [dict(A, decision="hold")], "accepted_ids": []},
      "archie": PARTIAL_ARCHIE}, "rey_blocked", ["A", "B"]),
    ({"rey": OK, "archie": {**PARTIAL_ARCHIE, "blocked_ids": []}}, "error:ValueError", ["A", "B"]),
])
def test_workflow_keeps_unsettled_ids_on_every_path(kwargs, status, held):
    result = process_paper(**kwargs)
    assert result["final_status"] == status
    assert result.get("held_claim_ids") == held


def test_workflow_retains_unverified_rey_response():
    result = process_paper({**MIXED, "dispositions": [A]})
    assert result["unverified_rey_response"]["dispositions"] == [A]
    assert "rey" not in result["stages"]


def test_workflow_auto_queue_questions_opt_in():
    """Enabling auto_queue_questions adds Discussion-mining prompt instructions, preserves results, and appends Dirk footer."""
    prompts_off: dict[str, str] = {}
    comments_off: dict[str, str] = {}
    res_off = process_paper(
        OK,
        auto_queue_questions=False,
        captured_prompts=prompts_off,
        captured_comments=comments_off,
    )
    assert res_off["final_status"] == "completed_through_rey"
    assert "open_questions" not in prompts_off["Dirk"]
    assert res_off["open_questions"] == []
    assert "Discussion questions mined:" not in comments_off["Dirk"]

    prompts_on: dict[str, str] = {}
    comments_on: dict[str, str] = {}
    mined = [{"question": "Does MEK inhibition prevent optic glioma progression?", "discussion_quote": "Future trials...", "source_year": 2024}]
    res_on = process_paper(
        OK,
        auto_queue_questions=True,
        open_questions=mined,
        captured_prompts=prompts_on,
        captured_comments=comments_on,
    )
    assert res_on["final_status"] == "completed_through_rey"
    assert "open_questions" in prompts_on["Dirk"]
    assert res_on["open_questions"] == mined
    assert "Discussion questions mined: 1 -> questions/backlog.jsonl" in comments_on["Dirk"]
