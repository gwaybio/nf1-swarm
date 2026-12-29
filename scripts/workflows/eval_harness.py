"""Antigravity `run_workflow` script: A/B harness & model-tier stability evaluator.

Supports two first-class modes via `Args["mode"]`:

1. `mode="ab"` (default): A/B behavioral evaluation for agentic harness PRs.
   Compares Control (`base_ref`, default `origin/main`) vs Treatment (`head_ref`)
   across all deterministic golden scenarios (Dirk, Otto, Otto Question QC,
   Archie, Rey, Graude, Stan, Agnes) with zero workspace side effects.

   Invoke from Antigravity via `run_workflow`:
       run_workflow(
           ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/eval_harness.py",
           Description="A/B harness eval: origin/main vs PR #2885",
           Args={
               "mode": "ab",
               "base_ref": "origin/main",
               "head_ref": "origin/graude/trim-agentic-harness",
               "pr_number": 2885,
               "post": False,
           },
       )

2. `mode="model_tier"`: Repeatable model-tier stability benchmark across all active
   swarm stages (`dirk`, `otto`, `otto_questions`, `archie`, `rey`, `stan`, `agnes`).
   Evaluates candidate model tiers (`inherit`, `flash`, `flash_lite`, `pro`) across
   `trials` repeated runs, records pass rates and median latencies, and writes
   structured JSON under `experiments/model-tier-stability/data/` (timestamped or
   named — never overwriting baseline `mutation_benchmark_results.json` or
   `replay_summary.json`).

   Invoke from Antigravity via `run_workflow`:
       run_workflow(
           ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/eval_harness.py",
           Description="Model-tier stability eval across all 7 swarm stages",
           Args={
               "mode": "model_tier",
               "ref": "origin/main",
               "models": ["inherit", "flash", "flash_lite"],
               "stages": ["dirk", "otto", "otto_questions", "archie", "rey", "stan", "agnes"],
               "trials": 3,
               "dry_run": False,
               "write_output": True,
               "output_name": "",  # blank -> timestamped model_tier_eval_<UTC>.json
           },
       )
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")

_MTE_PATH = REPO / "scripts" / "workflows" / "model_tier_eval.py"
_MTE_SPEC = importlib.util.spec_from_file_location("nf1_model_tier_eval", _MTE_PATH)
assert _MTE_SPEC is not None and _MTE_SPEC.loader is not None
_MTE = importlib.util.module_from_spec(_MTE_SPEC)
sys.modules[_MTE_SPEC.name] = _MTE
_MTE_SPEC.loader.exec_module(_MTE)

MODE = str(args.get("mode", "ab")).strip().lower()
DRY_RUN = bool(args.get("dry_run", False))

if MODE not in ("ab", "model_tier"):
    raise ValueError(f"Unknown eval_harness mode {MODE!r}; expected 'ab' or 'model_tier'")

if not bool(args.get("no_fetch", False)):
    subprocess.run(["git", "fetch", "origin"], cwd=REPO, capture_output=True, text=True, check=False)


if MODE == "model_tier":
    REF = str(args.get("ref", "origin/main"))
    MODELS = _MTE.normalize_models(args.get("models"))
    STAGES = _MTE.normalize_stages(args.get("stages"), default_stages=_MTE.MODEL_TIER_STAGES)
    TRIALS = int(args.get("trials", 3))
    WRITE_OUTPUT = bool(args.get("write_output", True))
    OUTPUT_NAME = str(args.get("output_name") or "").strip() or None
    OUTPUT_DIR = str(args.get("output_dir") or "").strip() or None
    MODEL_CONFIG = str(args.get("model_config") or "").strip() or None

    phase("Build model-tier benchmark plan")
    plan = _MTE.build_model_tier_plan(
        REPO,
        ref=REF,
        models=MODELS,
        stages=STAGES,
        trials=TRIALS,
        output_name=OUTPUT_NAME,
        output_dir=OUTPUT_DIR,
        config_path=MODEL_CONFIG or (REPO / "scripts" / "workflows" / "stage_models.yaml"),
    )
    log(
        f"Plan: ref={REF} ({plan['git_sha'][:10]}), models={MODELS}, "
        f"stages={STAGES}, trials={TRIALS}, total_calls={plan['total_calls']}, "
        f"planned_output={plan['planned_output_path']}"
    )

    if DRY_RUN:
        log("dry_run=True -> skipping agent execution.")
        print(json.dumps(plan, indent=2))
    else:
        phase("Load harness bundles")
        bundles = {}
        bundle_sizes = {}
        for stage in STAGES:
            bundles[stage], bundle_sizes[stage] = _MTE.load_bundle(REPO, REF, stage)
            log(f"  {stage:14s}: {bundle_sizes[stage]:,} chars (~{bundle_sizes[stage] // 4:,} tok)")

        scenarios = _MTE.select_scenarios(STAGES)
        jobs = [
            (model, trial_idx, sc)
            for model in MODELS
            for sc in scenarios
            for trial_idx in range(1, TRIALS + 1)
        ]

        phase(
            f"Run model-tier eval ({len(MODELS)} models x {len(scenarios)} scenarios "
            f"x {TRIALS} trials = {len(jobs)} isolated checks)"
        )

        async def run_tier_job(job):
            model, trial_idx, sc = job
            role = sc["role"]
            prompt = _MTE.build_eval_prompt(REF, role, bundles[role], sc)
            kw = {
                "schema": sc["schema"],
                "role": f"TierEval {model}:{sc['id']}#{trial_idx}",
                "workspace": "inherit",
            }
            if model != "inherit":
                kw["model"] = model
            t0 = time.monotonic()
            out = await agent(prompt, **kw)
            elapsed_s = round(time.monotonic() - t0, 3)
            passed = bool(sc["grade"](out))
            return {
                "model": model,
                "trial": trial_idx,
                "id": sc["id"],
                "role": role,
                "kind": sc.get("kind", "behavioral"),
                "passed": passed,
                "elapsed_s": elapsed_s,
                "output": out,
            }

        raw_results = await parallel(jobs, run_tier_job)

        phase("Aggregate & write report")
        ts_compact = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        report = _MTE.aggregate_model_tier_results(
            raw_results,
            ref=REF,
            git_sha=plan["git_sha"],
            models=MODELS,
            stages=STAGES,
            trials=TRIALS,
            scenarios=scenarios,
            stage_models_snapshot=plan["stage_models_snapshot"],
            bundle_sizes=bundle_sizes,
            run_id=f"model_tier_{ts_compact}",
        )
        markdown_report = _MTE.render_model_tier_markdown(report)
        log(markdown_report)

        output_path_str = ""
        if WRITE_OUTPUT:
            out_path = _MTE.resolve_output_path(
                REPO,
                output_name=OUTPUT_NAME,
                output_dir=OUTPUT_DIR,
                timestamp_utc=ts_compact,
            )
            _MTE.write_model_tier_report(report, out_path)
            try:
                output_path_str = str(out_path.relative_to(REPO))
            except ValueError:
                output_path_str = str(out_path)
            log(f"Wrote structured model-tier report to {output_path_str}")

        print(
            json.dumps(
                {
                    "mode": "model_tier",
                    "output_path": output_path_str,
                    "report": report,
                },
                indent=2,
            )
        )

else:
    BASE_REF = str(args.get("base_ref", "origin/main"))
    HEAD_REF = str(args.get("head_ref", "HEAD"))
    PR_NUMBER = args.get("pr_number")
    POST = bool(args.get("post", False))
    MODEL = args.get("model")  # None -> inherit
    ROLES = _MTE.normalize_stages(args.get("stages"), default_stages=_MTE.AB_EVAL_STAGES)
    SCENARIOS = _MTE.select_scenarios(ROLES)

    phase("Load harness bundles")
    bundles = {"base": {}, "head": {}}
    sizes = {"base": {}, "head": {}}
    for role in ROLES:
        bundles["base"][role], sizes["base"][role] = _MTE.load_bundle(REPO, BASE_REF, role)
        bundles["head"][role], sizes["head"][role] = _MTE.load_bundle(REPO, HEAD_REF, role)
        log(
            f"  {role:14s}: {BASE_REF}={sizes['base'][role]:,} chars (~{sizes['base'][role] // 4:,} tok) "
            f"-> {HEAD_REF}={sizes['head'][role]:,} chars (~{sizes['head'][role] // 4:,} tok)"
        )

    if DRY_RUN:
        log(
            f"dry_run=True -> planned A/B eval: {len(SCENARIOS)} scenarios x 2 arms = "
            f"{len(SCENARIOS) * 2} isolated checks across roles={ROLES}."
        )
        print(
            json.dumps(
                {
                    "mode": "ab",
                    "dry_run": True,
                    "base_ref": BASE_REF,
                    "head_ref": HEAD_REF,
                    "roles": ROLES,
                    "scenario_count": len(SCENARIOS),
                    "total_calls": len(SCENARIOS) * 2,
                    "sizes": sizes,
                },
                indent=2,
            )
        )
    else:
        phase(
            f"Run A/B eval ({len(SCENARIOS)} scenarios x 2 arms = {len(SCENARIOS) * 2} isolated checks)"
        )
        jobs = [
            (arm, ref, sc)
            for arm, ref in (("base", BASE_REF), ("head", HEAD_REF))
            for sc in SCENARIOS
        ]

        async def run_one(job):
            arm, ref, sc = job
            role = sc["role"]
            prompt = _MTE.build_eval_prompt(ref, role, bundles[arm][role], sc)
            kw = {"schema": sc["schema"], "role": f"Eval {arm}:{sc['id']}", "workspace": "inherit"}
            if MODEL:
                kw["model"] = MODEL
            out = await agent(prompt, **kw)
            passed = bool(sc["grade"](out))
            return {
                "arm": arm,
                "id": sc["id"],
                "role": role,
                "title": sc["title"],
                "passed": passed,
                "output": out,
            }

        raw_results = await parallel(jobs, run_one)

        phase("Scorecard")
        by_id = {}
        for r in raw_results:
            by_id.setdefault(r["id"], {})[r["arm"]] = r

        markdown_report, base_pass, head_pass, regressions, improvements = _MTE.render_ab_markdown(
            BASE_REF, HEAD_REF, SCENARIOS, by_id, sizes, ROLES
        )
        log(markdown_report)

        posted_url = ""
        if POST and PR_NUMBER is not None:
            with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
                tf.write(markdown_report)
                body_path = tf.name
            try:
                res = subprocess.run(
                    ["gh", "pr", "comment", str(PR_NUMBER), "--body-file", body_path],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                posted_url = res.stdout.strip()
                log(f"Posted A/B eval comment to PR #{PR_NUMBER}: {posted_url}")
            finally:
                Path(body_path).unlink(missing_ok=True)

        print(
            json.dumps(
                {
                    "mode": "ab",
                    "base_ref": BASE_REF,
                    "head_ref": HEAD_REF,
                    "base_pass": base_pass,
                    "head_pass": head_pass,
                    "total": len(SCENARIOS),
                    "regressions": [x[0] for x in regressions],
                    "improvements": [x[0] for x in improvements],
                    "sizes": sizes,
                    "posted_url": posted_url,
                    "results": by_id,
                },
                indent=2,
            )
        )
