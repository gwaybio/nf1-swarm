# Swarm Memory & Pipeline Run Logs

This directory holds the append-only operational run log for `nf1-swarm`:

| Path | Purpose | Writer | Readers |
|---|---|---|---|
| `claim_pipeline_runs_log.jsonl` | Reproducible JSONL log of every batch claim-extraction wave (`run_id`, timestamps, `start_sha`/`end_sha`, exact `args`, accepted/rejected IDs, newly queued issues, and per-paper outcomes) | `scripts/claim_pipeline_queue.py log-run` | Graude, Gregory, wave audits |

The legacy `nightly_stats.py` / `.github/workflows/nightly-stats.yml` briefings and empty `episodes/` stub were retired (see `#176`): live repo state comes directly from `git`, `gh`, `scripts/claim_pipeline_queue.py`, and `.github/workflows/update-stats.yml`.
