# Model-Tier Selection & Extraction Stability Experiment

Evaluates whether lighter Gemini model tiers (`flash`, `flash_lite`) can replace Gemini Neon Medium (`inherit`) for high-volume `nf1-swarm` worker stages (**Dirk** extraction, **Otto** ontology grounding) under a fixed Neon PI curation gate (**Rey**).

## Contents
- `model_tier_stability_experiment.ipynb` — Fully executed, self-contained analysis notebook (reads only `data/`).
- `model_tier_stability_figure.png` / `.svg` — 3-panel publication figure summarizing both experiments.
- `data/mutation_benchmark_results.json` — Experiment 1 raw results (`n = 360` single-turn mutation/rule trials across `inherit`, `flash`, `flash_lite`).
- `data/replay_summary.json` — Experiment 2 summary (`n = 18` blind end-to-end paper replays on `PMID:26457647` and `PMID:20200958` + curated gold baselines).

## Summary Decision
Keep all four pipeline stages (`dirk`, `otto`, `archie`, `rey`) on `inherit` (Neon) in `scripts/workflows/stage_models.yaml`:
- `flash_lite` degraded on Rey (`83.3%`, 2/10 false rejections) in the synthetic mutation benchmark.
- In full-text end-to-end replays, `Neon` workers achieved higher Rey acceptance (**98.7%** vs. **94.0%**) and **1.6× faster** Otto grounding (**5.6m** vs. **8.8m** mean; **5.9m** vs. **11.2m** on Wang 2010).
