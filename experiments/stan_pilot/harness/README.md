# Stan pilot harness (trial prototype)

Portable instructions for generating candidate Assertions and a minimal single-case runner. Part of the matched pilot in issue 5650; not production code, not governance, no CI. Emily's `experiments/stan_pilot/software/` builds the inputs and validates the results; this directory shares no file with it.

## Contract
- **Input**, one JSON file per case: `run_id`, `question`, `packet` = `{revision, requested, claims}` (only allowed records), `provenance` (opaque: never read, never sent).
- **The model sees** `instructions.md` (system message) plus the question and the packet as JSON (user message). Nothing else: no run_id, no provenance, no grading text.
- **Output**, one JSON object: `{run_id, output, metrics, error}`. `output` is the model's `{"candidates": [...], "abstention_reason": ...}` or `null` on error; `error` is `null` on success, else `<kind>: <detail>`. Kinds: `input_invalid`, `input_too_large`, `transport`, `empty_response`, `truncated_output`, `invalid_json`, `shape`.
- **Metrics**: `model, reasoning_effort, input_tokens, output_tokens, cached_tokens, reasoning_tokens, elapsed_seconds, cost_usd`; `null` when unknown, never 0. `input_tokens` includes cached tokens and `output_tokens` includes reasoning tokens (OpenAI-compatible convention). `model` is the one the provider reports, else the one asked for; `reasoning_effort` is what was sent. `elapsed_seconds` is the model call only. `cost_usd` is computed only from `--price-input/--price-output/--price-cached` (USD per million tokens); no rates are built in, and a cached price is never guessed.
- Exit code 0: result written, `error` null. 1: result written with an error. 2: usage problem, nothing written.

## Run it
```
# offline, no model: replay the saved response for the synthetic example
uv run --frozen python experiments/stan_pilot/harness/run_case.py experiments/stan_pilot/harness/example_case.json --fixture experiments/stan_pilot/harness/example_response.json
# show the exact prompt and its hashes; calls nothing
uv run --frozen python experiments/stan_pilot/harness/run_case.py CASE.json --dry-run
# tests (offline; the openai adapter is tested against a localhost stub)
uv run --frozen --extra dev pytest experiments/stan_pilot/harness -q
```
Real model calls are off by default. The `command` and `openai` adapters refuse to run without `--live`:
```
OPENAI_API_KEY=... uv run --frozen python experiments/stan_pilot/harness/run_case.py CASE.json --adapter openai --live \
  --base-url https://HOST/v1 --model MODEL --reasoning-effort LEVEL --max-output-tokens N --out SCRATCH/result.json --save-raw SCRATCH/raw.txt
```
`openai` posts to `{base-url}/chat/completions` (no default URL; key from the environment variable named by `--api-key-env`). `command` runs any local program that reads `{system, user, model, reasoning_effort}` on stdin and prints `{text, usage, model?}`, so another provider needs only a small wrapper. One call per run, no retries, no fallback. `--max-input-chars` refuses an oversized prompt instead of truncating it. Keep `--out` and `--save-raw` in scratch, not in the repository.

## What is not done (deferred)
- **No real model call has been made.** The `openai` adapter has run only against a localhost stub that mimics the usage fields; the live response shape of any provider, and which provider the pilot uses, are unknown. The `command` adapter has run only against a local stub program.
- Reasoning-effort support and the reporting of reasoning tokens depend on the provider and model; where a provider does not report a field the metric is `null`.
- Only the top-level output shape is checked here. Candidate fields, roles, claim IDs and the evidence boundary belong to the results validation in `software/`.
- No token ceiling: `--max-input-chars` is a character proxy because no tokenizer is bundled.
- No randomized arm order, scheduling, spend or wall-time caps, or multi-case loop: those belong to the pilot launcher, which does not exist yet. The 16-call stop point is not enforced here.
- `instructions.md` is a first draft derived from the read-only Stan prototype's principles; it has not been tested on any model. Changing it changes `system_sha256` (see `--dry-run`), which the pilot should record per run.
