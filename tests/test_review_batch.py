"""The review gate checks coverage, never the correctness of scientific judgments."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import check_review_batch as gate

GATE = Path(__file__).resolve().parents[1] / "scripts" / "check_review_batch.py"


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


def _stub_env(agent):
    """Globals the exec'd workflow body needs; shared with the coverage test below."""
    env = {"asyncio": asyncio, "agent": agent, "gate": gate, "REPO": GATE.parents[1], "QUEUE_CLI": "", "INCLUDE_ARCHIE": True,
           "AUTO_QUEUE_QUESTIONS": False, "prefetch_paper_text": lambda _pmid: None,
           "Path": Path, "log": lambda *_: None, "post_issue_comment": lambda *_: None}
    env.update({f"{r}_{k}": "" for r in ("DIRK", "OTTO", "ARCHIE", "REY") for k in ("SCHEMA", "MODEL")})
    return env


def process_paper(rey, archie=None, otto_status="ok", dirk_status="ok"):
    """Run the real per-paper workflow function with stub agents and no side effects."""
    source = (GATE.parent / "workflows" / "claim_pipeline.py").read_text()
    body = source[source.index("async def process_one_paper"):source.index("# ── Main continuous")]

    async def agent(_prompt, role, **_kwargs):
        stage = role.split()[0]
        if stage == "Dirk":
            return {"status": dirk_status, "commit_sha": "abc1234", "summary": "", "primary_pending_ids": ["A", "B"],
                    "needs_archie": archie is not None}
        if stage == "Otto":
            return {"status": otto_status, "commit_sha": "abc1234", "summary": ""}
        if stage == "Archie":
            return archie
        if isinstance(rey, Exception):
            raise rey
        return {"summary": "", **rey}

    env = _stub_env(agent)
    exec(body, env)  # noqa: S102 - our own runner script, which cannot be imported
    item = {"issue_number": 0, "pmid": "1", "title": "", "paper_type": "", "local_pdf": "x"}
    return asyncio.run(env["process_one_paper"](item))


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


def test_stub_env_covers_every_global_the_workflow_uses():
    """`process_paper` execs the real function, so a new module-level constant in
    claim_pipeline.py silently raises NameError inside its own except block and
    surfaces as `error:NameError`. Name the missing global instead."""
    import ast
    import builtins

    source = (GATE.parent / "workflows" / "claim_pipeline.py").read_text()
    fn = ast.parse(source[source.index("async def process_one_paper"):source.index("# ── Main continuous")]).body[0]
    assert isinstance(fn, ast.AsyncFunctionDef)
    bound = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    bound |= {a.arg for a in fn.args.args}
    bound |= {f.name for f in ast.walk(fn) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    bound |= {h.name for h in ast.walk(fn) if isinstance(h, ast.ExceptHandler) and h.name}
    used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}

    missing = sorted(used - bound - set(_stub_env(None)) - set(dir(builtins)))
    assert missing == [], f"add to _stub_env(): {missing}"
