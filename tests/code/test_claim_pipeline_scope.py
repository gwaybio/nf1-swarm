"""Offline unit tests for 3-scope paper classification and 1-hop circuit breaker in claim_pipeline.py."""
from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPO / "scripts" / "workflows" / "claim_pipeline.py"
EXPECTED_SCOPES = ["core_germline_nf1", "somatic_or_peripheral", "off_topic"]


def _parse_workflow_ast() -> ast.Module:
    src = WORKFLOW_PATH.read_text(encoding="utf-8")
    return compile(
        src,
        str(WORKFLOW_PATH),
        "exec",
        flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT,
    )


def _load_workflow_defs(extra_globals: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute only top-level schema constants and function defs from claim_pipeline.py."""
    tree = _parse_workflow_ast()
    selected: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in ("filter_cited_pmids_for_scope", "process_one_paper"):
                selected.append(node)
        elif isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any(name.endswith("_SCHEMA") for name in targets):
                selected.append(node)

    ns: dict[str, Any] = {
        "REPO": REPO,
        "QUEUE_CLI": REPO / "scripts" / "claim_pipeline_queue.py",
        "INCLUDE_ARCHIE": False,
        "log": lambda msg: None,
    }
    if extra_globals:
        ns.update(extra_globals)

    mod = ast.Module(body=selected, type_ignores=[])
    ast.fix_missing_locations(mod)
    exec(compile(mod, str(WORKFLOW_PATH), "exec"), ns)
    return ns


def test_claim_pipeline_compiles_with_top_level_await():
    src = WORKFLOW_PATH.read_text(encoding="utf-8")
    code = compile(src, str(WORKFLOW_PATH), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    assert code is not None


def test_dirk_schema_requires_exact_three_paper_scopes():
    tree = _parse_workflow_ast()
    dirk_schema = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "DIRK_SCHEMA":
                    dirk_schema = ast.literal_eval(node.value)
    assert isinstance(dirk_schema, dict)
    assert "paper_scope" in dirk_schema["required"]
    assert dirk_schema["properties"]["paper_scope"] == {
        "type": "string",
        "enum": EXPECTED_SCOPES,
    }


def test_filter_cited_pmids_for_scope_blocks_non_core_fail_closed():
    ns = _load_workflow_defs()
    fn = ns["filter_cited_pmids_for_scope"]
    assert fn("core_germline_nf1", ["11111111", "22222222"]) == ["11111111", "22222222"]
    assert fn("somatic_or_peripheral", ["11111111"]) == []
    assert fn("off_topic", ["11111111"]) == []
    assert fn(None, ["11111111"]) == []
    assert fn("unexpected_scope", ["11111111"]) == []


def test_process_one_paper_circuit_breaker_for_all_three_scopes():
    item_base = {
        "issue_number": 901,
        "pmid": "12345678",
        "paper_type": "primary",
        "title": "[DIRK] Read: Test Paper — PMID:12345678 — OA",
    }

    # 1. core_germline_nf1: keeps cited_primary_pmids and completes through Rey
    logs_core: list[str] = []
    called_core: list[str] = []

    async def fake_agent_core(prompt: str, *, schema: dict, role: str, workspace: str) -> dict:
        called_core.append(role.split()[0])
        if role.startswith("Dirk"):
            return {
                "status": "ok",
                "paper_scope": "core_germline_nf1",
                "issue_number": 901,
                "pmid": "12345678",
                "commit_sha": "aaa111",
                "primary_pending_ids": ["pending_11111111"],
                "secondary_pending_ids": [],
                "cited_primary_pmids": ["22222222", "33333333"],
                "needs_archie": False,
                "archie_reason": "",
                "summary": "Core NF1 paper.",
            }
        if role.startswith("Otto"):
            return {"status": "ok", "commit_sha": "bbb222", "grounded_ids": ["pending_11111111"], "summary": "Grounded."}
        return {"status": "ok", "commit_sha": "ccc333", "accepted_ids": ["C9001"], "rejected_ids": [], "summary": "Accepted."}

    ns_core = _load_workflow_defs({"agent": fake_agent_core, "log": logs_core.append})
    res_core = asyncio.run(ns_core["process_one_paper"](item_base))
    assert res_core["paper_scope"] == "core_germline_nf1"
    assert res_core["cited_primary_pmids"] == ["22222222", "33333333"]
    assert res_core["final_status"] == "completed_through_rey"
    assert called_core == ["Dirk", "Otto", "Rey"]
    assert not any("Skipping auto-queue" in m for m in logs_core)

    # 2. somatic_or_peripheral: extracts genuine NF1 claims through Otto+Rey, drops cited PMIDs
    logs_som: list[str] = []
    called_som: list[str] = []

    async def fake_agent_somatic(prompt: str, *, schema: dict, role: str, workspace: str) -> dict:
        called_som.append(role.split()[0])
        if role.startswith("Dirk"):
            return {
                "status": "ok",
                "paper_scope": "somatic_or_peripheral",
                "issue_number": 902,
                "pmid": "23456789",
                "commit_sha": "ddd444",
                "primary_pending_ids": ["pending_22222222"],
                "secondary_pending_ids": [],
                "cited_primary_pmids": ["44444444"],  # must be stripped by circuit breaker
                "needs_archie": False,
                "archie_reason": "",
                "summary": "Sporadic melanoma cohort with 1 somatic NF1 finding.",
            }
        if role.startswith("Otto"):
            return {"status": "ok", "commit_sha": "eee555", "grounded_ids": ["pending_22222222"], "summary": "Grounded."}
        return {"status": "ok", "commit_sha": "fff666", "accepted_ids": ["C9002"], "rejected_ids": [], "summary": "Accepted."}

    ns_som = _load_workflow_defs({"agent": fake_agent_somatic, "log": logs_som.append})
    res_som = asyncio.run(ns_som["process_one_paper"]({**item_base, "issue_number": 902, "pmid": "23456789"}))
    assert res_som["paper_scope"] == "somatic_or_peripheral"
    assert res_som["cited_primary_pmids"] == []
    assert res_som["final_status"] == "completed_through_rey"
    assert called_som == ["Dirk", "Otto", "Rey"]
    assert any("Skipping auto-queue for #902 (paper_scope=somatic_or_peripheral)" in m for m in logs_som)

    # 3. off_topic with status="skipped": drops cited PMIDs and skips Otto/Rey
    logs_off: list[str] = []
    called_off: list[str] = []

    async def fake_agent_off(prompt: str, *, schema: dict, role: str, workspace: str) -> dict:
        called_off.append(role.split()[0])
        return {
            "status": "skipped",
            "paper_scope": "off_topic",
            "issue_number": 903,
            "pmid": "34567890",
            "commit_sha": "ggg777",
            "primary_pending_ids": [],
            "secondary_pending_ids": [],
            "cited_primary_pmids": ["55555555"],  # must be stripped by circuit breaker
            "needs_archie": False,
            "archie_reason": "",
            "summary": "Off-topic paper; 0 claims extracted and recorded as skipped.",
        }

    ns_off = _load_workflow_defs({"agent": fake_agent_off, "log": logs_off.append})
    res_off = asyncio.run(ns_off["process_one_paper"]({**item_base, "issue_number": 903, "pmid": "34567890"}))
    assert res_off["paper_scope"] == "off_topic"
    assert res_off["cited_primary_pmids"] == []
    assert res_off["final_status"] == "dirk_skipped"
    assert called_off == ["Dirk"]
    assert any("Skipping auto-queue for #903 (paper_scope=off_topic)" in m for m in logs_off)
