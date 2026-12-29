# Model-Tier Selection & Extraction Stability Experiment

Evaluates whether lighter Gemini model tiers (`flash`, `flash_lite`) or heavier tiers (`pro`) can replace the coordinator's active model (`inherit`) across all active `nf1-swarm` pipeline stages without degrading scientific or governance accuracy.

## Contents
- `model_tier_stability_experiment.ipynb` — Fully executed, self-contained Dec 2026 baseline analysis notebook (reads only `data/`).
- `model_tier_stability_figure.png` / `.svg` — 3-panel publication figure summarizing the Dec 2026 baseline experiments.
- `data/mutation_benchmark_results.json` — Protected Dec 2026 baseline Experiment 1 raw results (`n = 360` single-turn mutation/rule trials across `inherit`, `flash`, `flash_lite` on `dirk`, `otto`, `archie`, `rey`).
- `data/replay_summary.json` — Protected Dec 2026 baseline Experiment 2 summary (`n = 18` blind end-to-end paper replays on `PMID:26457647` and `PMID:20200958` + curated gold baselines).

## Baseline Summary Decision (Dec 2026)
Keep all seven active pipeline stages (`dirk`, `otto`, `archie`, `rey`, `otto_questions`, `stan`, `agnes`) on `inherit` in `scripts/workflows/stage_models.yaml`:
- `flash_lite` degraded on Rey (`83.3%`, 2/10 false rejections) in the synthetic mutation benchmark.
- In full-text end-to-end replays, `Neon` (`inherit`) workers achieved higher Rey acceptance (**98.7%** vs. **94.0%**) and **1.6× faster** Otto grounding (**5.6m** vs. **8.8m** mean; **5.9m** vs. **11.2m** on Wang 2010).

## Repeatable Re-Evaluation Procedure

Model-tier stability evaluation is wired into `scripts/workflows/eval_harness.py` (`mode="model_tier"`) and its stdlib CLI/library `scripts/workflows/model_tier_eval.py`. Coverage spans all seven active pipeline stages:

| Stage | Skill | Scenarios |
|---|---|---:|
| `dirk` | `nf1-extract-claims` | 3 |
| `otto` | `nf1-ground-claims` | 3 |
| `otto_questions` | `nf1-curate-questions` | 3 |
| `archie` | `nf1-verify-claims` | 3 |
| `rey` | `nf1-curate-claims` | 3 |
| `stan` | `nf1-assess-evidence` | 7 |
| `agnes` | `nf1-curate-assertions` | 5 |

### 1. Inspect the benchmark plan locally (`--dry-run`, zero LLM calls)

```bash
# Preview the full 7-stage plan in Markdown or JSON
uv run python scripts/workflows/model_tier_eval.py --dry-run --ref origin/main --models inherit,flash,flash_lite --trials 3 --format markdown

# List configured stage tiers and scenario counts
uv run python scripts/workflows/model_tier_eval.py --list-stages

# Validate an existing report JSON (including the Dec 2026 baseline)
uv run python scripts/workflows/model_tier_eval.py --validate-report experiments/model-tier-stability/data/mutation_benchmark_results.json
```

### 2. Run a live repeatable evaluation via Antigravity (`run_workflow`)

Ask Graude to run `scripts/workflows/eval_harness.py` with `mode="model_tier"`:

```python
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
        "output_name": "",  # blank -> timestamped experiments/model-tier-stability/data/model_tier_eval_<UTC>.json
    },
)
```

Output is written as structured JSON under `experiments/model-tier-stability/data/` using a timestamped filename (`model_tier_eval_<YYYYMMDDTHHMMSSZ>.json`) or a custom `output_name`. The writer explicitly refuses to overwrite the protected Dec 2026 baseline files (`mutation_benchmark_results.json` and `replay_summary.json`).

### 3. Governance rule for updating `scripts/workflows/stage_models.yaml`

Whenever you propose changing a stage's model tier in `scripts/workflows/stage_models.yaml`:
1. Run `eval_harness.py` (`mode="model_tier"`) on `origin/main` covering at least the modified stage(s) with `trials >= 3` (or `trials = 10` for production tier promotions).
2. Validate and commit the resulting timestamped JSON under `experiments/model-tier-stability/data/`.
3. Cite the exact JSON file path, `run_id`, per-stage pass rates, and median latencies in the commit message / PR description updating `scripts/workflows/stage_models.yaml`.
