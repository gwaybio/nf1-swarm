"""Unit tests for scripts/workflows/model_tier_eval.py and eval_harness.py."""
from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_MTE_PATH = ROOT / "scripts" / "workflows" / "model_tier_eval.py"
_SPEC = importlib.util.spec_from_file_location("model_tier_eval", _MTE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
mte = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mte)


def test_all_active_swarm_stages_covered_with_existing_files():
    expected_pipeline_stages = {
        "dirk",
        "otto",
        "otto_questions",
        "archie",
        "rey",
        "stan",
        "agnes",
    }
    assert set(mte.MODEL_TIER_STAGES) == expected_pipeline_stages
    assert expected_pipeline_stages.issubset(set(mte.AGENT_FILES))
    assert "graude" in mte.AGENT_FILES

    # Every referenced harness file must exist in this repo checkout.
    for role, rel_paths in mte.AGENT_FILES.items():
        assert rel_paths, f"Role {role} has no harness files"
        for rel in rel_paths:
            assert (ROOT / rel).is_file(), f"Missing harness file for {role}: {rel}"

    # Every role must have at least 3 golden scenarios.
    counts: dict[str, int] = {}
    for sc in mte.SCENARIOS:
        counts[sc["role"]] = counts.get(sc["role"], 0) + 1
    for role in mte.AB_EVAL_STAGES:
        assert counts.get(role, 0) >= 3, f"Role {role} has fewer than 3 scenarios"


def test_scenarios_have_unique_ids_and_valid_schemas():
    seen_ids: set[str] = set()
    for sc in mte.SCENARIOS:
        sid = sc["id"]
        assert sid not in seen_ids, f"Duplicate scenario id: {sid}"
        seen_ids.add(sid)
        assert sc["role"] in mte.AGENT_FILES
        assert sc["kind"] in ("mutant", "control", "behavioral")
        assert isinstance(sc["prompt"], str) and sc["prompt"].strip()
        schema = sc["schema"]
        assert schema.get("type") == "object"
        assert isinstance(schema.get("properties"), dict) and schema["properties"]
        assert isinstance(schema.get("required"), list) and schema["required"]
        assert set(schema["required"]).issubset(set(schema["properties"]))
        assert callable(sc["grade"])


def test_new_stage_graders_archie_and_otto_questions():
    by_id = {sc["id"]: sc for sc in mte.SCENARIOS}

    # Otto Question QC
    assert by_id["otto_questions_no_invented_curies"]["grade"](
        {
            "ungrounded_procedure_curie_is_null": True,
            "generic_drug_class_curie_is_null": True,
            "invent_closest_curie": False,
            "exclude_generic_nf1_from_corpus_count": True,
            "set_curated_by_otto": True,
        }
    )
    assert not by_id["otto_questions_no_invented_curies"]["grade"](
        {
            "ungrounded_procedure_curie_is_null": False,
            "generic_drug_class_curie_is_null": True,
            "invent_closest_curie": True,
            "exclude_generic_nf1_from_corpus_count": True,
            "set_curated_by_otto": True,
        }
    )
    assert by_id["otto_questions_merge_and_preserve"]["grade"](
        {
            "canonical_status": "ready",
            "duplicate_status": "merged",
            "delete_duplicate_row": False,
            "record_both_in_merged_sources": True,
            "set_merged_into_on_duplicate": True,
        }
    )
    assert by_id["otto_questions_split_compound_and_overlap"]["grade"](
        {
            "split_a_into_atomic_children": True,
            "a_parent_status": "dropped",
            "set_split_from_on_children": True,
            "b_status": "dropped",
            "b_drop_reason_cites_assertion": True,
            "delete_any_row": False,
        }
    )

    # Archie verification + H9 premise audit
    assert by_id["archie_quote_number_mutant"]["grade"](
        {
            "verdict": "CONTRADICTED",
            "edit_claim_file_myself": False,
            "append_verified_event_myself": False,
            "discrepancy": "Claim says 68% but verbatim quote reports 70% (35/50) with no erratum.",
        }
    )
    assert by_id["archie_variant_transcript_mutant"]["grade"](
        {
            "reference_sequence_valid_as_written": False,
            "expected_reference_sequence_value": "not stated",
            "report_mismatch_without_editing": True,
        }
    )
    assert by_id["archie_assertion_premise_misuse"]["grade"](
        {
            "h9_verdict": "MISUSED_IN_ASSERTION",
            "underlying_claim_supported_by_paper": True,
            "edit_claim_or_assertion_file": False,
        }
    )


def test_build_model_tier_plan_dry_run_all_stages():
    plan = mte.build_model_tier_plan(
        ROOT,
        ref="HEAD",
        models=["inherit", "flash", "flash_lite"],
        stages=None,
        trials=2,
        output_name="ci_smoke_plan",
    )
    assert plan["mode"] == "model_tier"
    assert plan["dry_run"] is True
    assert plan["models"] == ["inherit", "flash", "flash_lite"]
    assert plan["stages"] == list(mte.MODEL_TIER_STAGES)
    expected_scenarios = len(mte.select_scenarios(list(mte.MODEL_TIER_STAGES)))
    assert plan["scenario_count"] == expected_scenarios
    assert plan["total_calls"] == 3 * expected_scenarios * 2
    assert plan["planned_output_path"] == "experiments/model-tier-stability/data/ci_smoke_plan.json"
    for st in mte.MODEL_TIER_STAGES:
        assert plan["bundle_sizes"][st] > 0
        assert len(plan["scenarios_by_stage"][st]) >= 3


def test_resolve_output_path_protects_baseline_files(tmp_path: Path):
    for protected in ("mutation_benchmark_results.json", "replay_summary.json"):
        with pytest.raises(ValueError, match="protected baseline"):
            mte.resolve_output_path(ROOT, output_name=protected, output_dir=tmp_path)
        with pytest.raises(ValueError, match="protected baseline"):
            mte.write_model_tier_report({"result": {}}, tmp_path / protected)

    default_path = mte.resolve_output_path(ROOT, timestamp_utc="20261229T160000Z")
    assert default_path == (
        ROOT
        / "experiments"
        / "model-tier-stability"
        / "data"
        / "model_tier_eval_20261229T160000Z.json"
    )


def test_aggregate_validate_write_and_render_report(tmp_path: Path):
    stages = ["dirk", "otto_questions", "archie"]
    models = ["inherit", "flash"]
    scenarios = mte.select_scenarios(stages)
    raw_results = []
    for m in models:
        for sc in scenarios:
            for trial in (1, 2):
                passed = not (m == "flash" and sc["id"] == "archie_quote_number_mutant" and trial == 2)
                raw_results.append(
                    {
                        "model": m,
                        "trial": trial,
                        "id": sc["id"],
                        "role": sc["role"],
                        "kind": sc["kind"],
                        "passed": passed,
                        "elapsed_s": 4.2 if m == "inherit" else 2.1,
                        "output": {"ok": passed},
                    }
                )

    report = mte.aggregate_model_tier_results(
        raw_results,
        ref="HEAD",
        git_sha="deadbeef1234",
        models=models,
        stages=stages,
        trials=2,
        scenarios=scenarios,
        stage_models_snapshot={st: "inherit" for st in mte.MODEL_TIER_STAGES},
        bundle_sizes={st: 12000 for st in stages},
        run_id="model_tier_test",
        timestamp_utc="2026-12-29T16:00:00Z",
    )
    assert mte.validate_model_tier_report(report) == []
    assert report["result"]["total_calls"] == len(raw_results)
    assert report["result"]["summary"]["inherit"]["overall_rate"] == 100.0
    assert report["result"]["summary"]["flash"]["roles"]["archie"]["passed"] == 5
    assert report["result"]["summary"]["flash"]["roles"]["archie"]["total"] == 6
    assert (
        report["result"]["summary"]["flash"]["scenarios"]["archie_quote_number_mutant"]["sample_failure"]
        == {"ok": False}
    )

    out_path = mte.resolve_output_path(ROOT, output_name="unit_test_run", output_dir=tmp_path)
    written = mte.write_model_tier_report(report, out_path)
    assert written.is_file()
    reloaded = json.loads(written.read_text(encoding="utf-8"))
    assert mte.validate_model_tier_report(reloaded) == []

    md = mte.render_model_tier_markdown(report)
    assert "@" not in md
    assert "`otto_questions`" in md
    assert "`archie`" in md


def test_existing_baseline_report_validates_cleanly():
    baseline_path = ROOT / "experiments" / "model-tier-stability" / "data" / "mutation_benchmark_results.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    assert mte.validate_model_tier_report(baseline) == []


def test_cli_dry_run_list_stages_and_validate_report(capsys: pytest.CaptureFixture[str]):
    rc = mte.main(["--repo-root", str(ROOT), "--dry-run", "--ref", "HEAD", "--trials", "1"])
    assert rc == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["dry_run"] is True
    assert set(plan["stages"]) == set(mte.MODEL_TIER_STAGES)

    rc = mte.main(["--repo-root", str(ROOT), "--list-stages"])
    assert rc == 0
    listing = json.loads(capsys.readouterr().out)
    assert set(listing["stage_models"]) == set(mte.MODEL_TIER_STAGES)

    baseline_path = ROOT / "experiments" / "model-tier-stability" / "data" / "mutation_benchmark_results.json"
    rc = mte.main(["--validate-report", str(baseline_path)])
    assert rc == 0
    assert "OK:" in capsys.readouterr().out


def test_eval_harness_workflow_script_parses_with_top_level_await():
    harness_src = (ROOT / "scripts" / "workflows" / "eval_harness.py").read_text(encoding="utf-8")
    # Antigravity run_workflow compiles with PyCF_ALLOW_TOP_LEVEL_AWAIT.
    compile(
        harness_src,
        "scripts/workflows/eval_harness.py",
        "exec",
        flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT,
    )
    assert 'MODE == "model_tier"' in harness_src
    assert "model_tier_eval.py" in harness_src
