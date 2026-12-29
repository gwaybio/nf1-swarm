# Antigravity Workflows (`scripts/workflows/`)

Reusable Python workflow scripts orchestrated via Antigravity's `run_workflow` tool:

| Script | Purpose |
|---|---|
| `claim_pipeline.py` | Sliding worker pool for `Dirk -> Otto -> [Archie] -> Rey` claim extraction (`scripts/claim_pipeline_queue.py`) |
| `paper_runner.py` | Shared per-paper stage runner imported by `claim_pipeline.py` |
| `assertion_pipeline.py` | Batch Assertion synthesis (`Stan -> Agnes`) over `ready` rows in `questions/backlog.jsonl` |
| `mine_closed_discussions.py` | Batched Discussion/Conclusion open-question mining from processed OA papers (`questions/README.md`) |
| `review_pr.py` | Local full-repo read-only Antigravity PR reviewer (`scripts/review_pr.py`) |
| `eval_harness.py` | A/B behavioral harness eval (`mode="ab"`) and repeatable model-tier stability eval (`mode="model_tier"`) |
| `model_tier_eval.py` | Stdlib-only scenario registry, `--dry-run` benchmark planner, and report validator CLI for `eval_harness.py` |
| `stage_models.yaml` / `model_config.py` | Per-stage model configuration loader across all 7 active stages (`experiments/model-tier-stability/`) |

## Claim Pipeline (`claim_pipeline.py`)

Runs a continuous sliding worker pool of **`Dirk -> Otto -> [Archie] -> Rey`** (`concurrency` parallel slots, immediately pulling the next paper as soon as any slot finishes) up to `max_papers` without bloating any coordinator LLM context window and **without writing to the derived knowledge graph** (Kim is never called; LadybugDB rebuilds remain separate PI-approved steps):

1. **Continuous queue selection:** `scripts/claim_pipeline_queue.py list-ready` refills a shared queue of open, unprocessed `[DIRK]` GitHub issues (OA/PMC-ready by default, or an explicit `issues` list) with PMID-level deduplication (`seen_pmids`) across both `list-ready` and live queue refreshes so duplicate open issues for the same PMID are never dispatched concurrently.
2. **Per-paper isolated pipeline** (wrapped in `try/except` so one failure never stops the wave):
   - **Dirk:** Creates a fresh worktree (`scripts/new_worktree.sh`), checks PubMed for `ErratumIn`, extracts Stage-1 claims (primary claims, or `source_tier: secondary` leads + adopted `ECO:0000034` guidelines for reviews), validates, pushes via `push-worktree` (which updates `literature/processed.md` atomically after rebase), removes the worktree, posts `[Dirk] STATUS:`, and returns cited primary PMIDs.
   - **Otto:** Creates a fresh worktree, grounds primary claims to canonical CURIEs (skipping `source_tier: secondary` leads), validates, pushes + cleans up worktree, and posts `[Otto] STATUS:`.
   - **Archie (conditional):** Runs read-only verification if Dirk flagged an erratum or quote/number uncertainty; holds the paper for the PI if `CONTRADICTED`.
   - **Rey:** Creates a fresh worktree, reviews every primary claim against its verbatim `source_quote`, runs `accept_claim()` / `reject_claim()` (`C####` / `R####`, skipping secondary leads), runs the claim validators (`claim_validator.py`, `check_cited_pmids.py`, `check_claim_folders.py`; full `pytest` runs in CI on `main`), pushes + cleans up worktree, and posts `[Rey] STATUS:`.
3. **Deterministic cited-paper auto-queue (optional):** When `auto_queue_cited=True`, Python takes Dirk's `cited_primary_pmids`, deduplicates them against `claims/`, `literature/processed.md`, `literature/queue.md`, and all open/closed GitHub issues, verifies new PMIDs via `scripts/verify_paper.py`, and opens new `[DIRK] Read:` issues (capped by `max_new_issues_per_paper`). Dirk never opens issues directly.
4. **Reproducible JSONL run log:** On every non-dry run (`log_run=True`), appends one compact JSON record to `logs/claim_pipeline_runs_log.jsonl` (recording `run_id`, timestamps, `start_sha`/`end_sha`, exact `args`, accepted/rejected IDs, newly queued issues, and per-paper outcomes) via an isolated Graude worktree so `/home/gway/repos/nf1-swarm` stays clean for the 5-minute sync cron.

---

## Prerequisites

1. **Antigravity permissions:** Enable **Global Turbo** in Antigravity Settings before unattended runs. Under sandboxed `Request Review`, background subagents time out after 60s when creating sibling worktrees (`~/repos/nf1-swarm-*`), pushing over SSH, or hitting NCBI/OLS4/GitHub APIs. Repo-level hooks (`scripts/refuse_main_push.sh`, `scripts/enforce_coauthor.sh`) and claim validators remain active in Turbo.
2. **Environment:** No external database connection is required during extraction/curation — `scripts/reserve_claim_id.py` allocates atomic `C####+` / `R####+` IDs via a shared `flock`-guarded local counter under `<git-common-dir>` floored to `origin/main`. Set `NCBI_API_KEY` if available to raise PubMed E-utilities throughput from 3 req/s to 10 req/s.
3. **Shared checkout:** Confirm `/home/gway/repos/nf1-swarm` is on `main` and synced with `origin/main`.
4. **Model choice:** Use your strongest reasoning model (e.g. Gemini 4 Neon High / Pro tier) and let `run_workflow` inherit it—fresh per-stage conversations keep context clean without dropping down to Flash for scientific extraction/grounding/curation.
5. **Recommended local CLI tools:** Alongside `git`, `uv`, and `gh`, installing `ripgrep` (`rg`), `jq`, `poppler-utils` (`pdftotext`/`pdftoppm`), and `tesseract-ocr` (`tesseract`) avoids wasted shell fallback turns and enables local PDF extraction/OCR for scanned paywalled papers:
   ```bash
   # Debian / Ubuntu
   sudo apt install ripgrep jq poppler-utils tesseract-ocr
   # macOS (Homebrew)
   brew install ripgrep jq poppler tesseract
   ```

---

## Usage

### 1. Preview the queue from the terminal (`scripts/claim_pipeline_queue.py`)

```bash
# Preview the next 10 ready OA [DIRK] issues
uv run python scripts/claim_pipeline_queue.py list-ready --limit 10

# Preview specific issue numbers
uv run python scripts/claim_pipeline_queue.py list-ready --issues 192 193 194

# Check candidate PMIDs for duplicates across claims/, processed.md, queue.md, and GitHub issues
# (list-ready, dedup-check, and queue-cited fetch origin/main and union it with local files by default;
# pass --no-fetch to skip the git fetch when offline or testing)
uv run python scripts/claim_pipeline_queue.py dedup-check --pmids 27931045 25742481

# Dry-run cited-paper queuing without opening issues
uv run python scripts/claim_pipeline_queue.py queue-cited --pmids 25885768 --source-issue 192 --dry-run
```

### 2. Launch via Antigravity (`run_workflow`)

Ask Graude in a fresh chat (use `/goal` for long overnight runs):

- **Targeted 3-paper smoke test:**
  > Run `scripts/workflows/claim_pipeline.py` via `run_workflow` with `issues=[195, 196, 197]`, `max_papers=3`, `concurrency=3`, `auto_queue_cited=True`, `max_new_issues_per_paper=5`, `log_run=True`.

- **100-paper unattended run (overnight):**
  > `/goal` Run `scripts/workflows/claim_pipeline.py` via `run_workflow` with `max_papers=100`, `concurrency=5`, `oa_only=True`, `auto_queue_cited=True`, `max_new_issues_per_paper=20`, `include_archie=True`, `log_run=True`. Report the final summary and any held/blocked issues when finished.

### `claim_pipeline.py` Arguments (`Args`)

| Arg | Default | Purpose |
|---|---:|---|
| `max_papers` | `100` | Maximum papers to attempt across all waves |
| `concurrency` | `3` | Papers processed in parallel per wave |
| `oa_only` | `True` | Only select PMC/ready OA `[DIRK]` issues |
| `queue_oa_only` | `True` | When `auto_queue_cited=True`, only open issues for OA cited PMIDs (`False` queues paywalled leads too) |
| `primary_only` | `False` | Skip review/guideline `[DIRK]` issues if `True` |
| `auto_queue_cited` | `True` | Deduplicate, verify, and open `[DIRK]` issues for newly cited primary PMIDs |
| `max_new_issues_per_paper` | `20` | Cap on new `[DIRK]` issues opened per completed paper |
| `include_archie` | `True` | Run Archie read-only verification when Dirk flags an erratum or quote uncertainty |
| `issues` | `[]` | Optional explicit GitHub issue numbers; empty list auto-picks from the open queue |
| `dry_run` | `False` | List selected queue items without spawning agents or logging to git |
| `log_run` | `True` | Append run summary to `logs/claim_pipeline_runs_log.jsonl` and push |

---

## Learnings & Benchmarks

### High-concurrency sliding pool (`concurrency=25`, Dec 2026)

Observed across full production waves after switching to local file-locked claim-ID counters and `seen_pmids` pool deduplication (runs `20261227T043323Z_11f292` and `20261227T105936Z_1ad78a`):

- **Wall-clock throughput:** **~99–140 papers/hr** and **~390–700 accepted claims/hr** end-to-end through `Dirk -> Otto -> [Archie] -> Rey` with 0 unexpected workflow errors.
- **GitHub rate limits:** High-volume bursts (100+ papers + 100+ new cited issues in 1 hour) can approach GitHub's ~500/hr content-creation secondary limit; `close_graphed_issues.py` now runs separately in nightly CI (`daily-health.yml`) with polite pacing so extraction waves don't compete for mutation quota.

### Earlier 100-paper runs (`concurrency=4`)

Observed across full production 100-paper batches:

- **Wall-clock throughput:** **~26–28 min per 4-paper wave** at `concurrency=4`, or **~11–12 hours per 100 papers** end-to-end (longer than the 3-paper smoke projection because full production batches include dense multi-claim clinical/molecular papers, occasional Archie fact-checks, and cited-paper verification).
- **Completion rate:** **~82–87% clean Rey completion rate** per batch; remaining papers are cleanly isolated by the per-paper `try/except` wrapper and flagged for follow-up (e.g., paywalled/malformed XML, transient API hiccups, or Archie holds) without stalling the wave.

### Initial Smoke Test (2026-12-10)

First unattended smoke test (`run_id: 20261210T193840Z_ed24bd`, `68b5377 -> 829548f`):

- **Throughput:** 3 dense primary OA papers (#192 Uusitalo 2017, #193 Seminog 2015, #194 Higham 2018) ran end-to-end through `Dirk -> Otto -> Rey` in **19m 20s** at `concurrency=3`, producing **51 accepted claims** (`C0065`–`C0115`, 0 rejected), opening **4** new OA issues (#214–#217), and skipping **18** duplicates.

### Operational Notes

- **Recommended concurrency (`4–6`, up to ~`8` max):**
  - Git and LadybugDB are not the bottleneck; **NCBI E-utilities** caps requests at **3 req/s** without an `NCBI_API_KEY` (10 req/s with a free key), and EBI OLS4 / SRI Node Normalizer throttle bursty traffic above ~6–8 concurrent Ottos.
  - Use **`concurrency=4` or `5`** without `NCBI_API_KEY`, or **`6–8`** with `NCBI_API_KEY` set.
- **Fresh `origin/main` + local union deduplication (`--no-fetch`):**
  - Because the shared checkout syncs on a 5-minute cron while parallel workers push directly to `origin/main`, `list-ready`, `dedup-check`, and `queue-cited` run a best-effort `git fetch origin main` and **union `origin/main` with local files** (`claims/`, `literature/processed.md`, `literature/queue.md`) so recently processed PMIDs are never re-dispatched or re-queued.
  - Pass **`--no-fetch`** to skip the network `git fetch` when running offline or in unit tests.
- **Zero-conflict parallel git & `literature/processed.md`:**
  - Distinct papers write distinct `claims/pending/pending_<hex>.json` files, but parallel Dirks would conflict if both appended adjacent rows to `literature/processed.md` before pushing, and concurrent pushes collide on `origin/main`.
  - `claim_pipeline_queue.py push-worktree` solves both by holding an `flock` on `<git-common-dir>/nf1-swarm-push.lock`, running `git fetch origin main && git rebase origin/main`, **then** appending to `literature/processed.md` and amending before pushing `HEAD:refs/heads/main`. Verified live against 4 concurrent `DESIGN.md` commits pushed to `origin/main` mid-run: **0 conflicts, 0 failed pushes**.
- **Safe `--no-track` worktree cleanup:**
  - Worktrees created by `scripts/new_worktree.sh` use `--no-track`, so `git branch -d` checks the shared checkout's `HEAD` (which lags `origin/main` between 5-minute sync-cron runs). `push-worktree --remove` verifies `git merge-base --is-ancestor <branch> origin/main` before deleting the local branch, leaving **0 leftover worktrees**.
- **Keep orchestration in code, not chat:**
  - Running 100 papers through a single conversational Graude chat accumulates 300+ tool turns and degrades context quality; keeping the outer loop in `run_workflow` keeps every stage fresh and deterministic.

---

## PR Review (`scripts/workflows/review_pr.py` + PR-Agent)

Two complementary PR review paths replace CodeRabbit (#177; never auto-runs on pushes/`synchronize`, drafts, or fork PRs):

### Option A — GitHub Action (`The-PR-Agent/pr-agent`)

Configured in `.pr_agent.toml` and `.github/workflows/pr-agent.yml` (MIT, BYOK via either `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` in GitHub Repository Secrets):

- **Automatic trigger (once per PR):** Runs `/review` automatically when a **non-draft, same-repo** PR is opened (`opened`) or marked ready for review (`ready_for_review`). Never runs on pushes (`synchronize`), reopens, drafts, or fork PRs.
- **Comment trigger (on-demand):** Post a comment on any PR starting with `/review`, `/improve`, `/describe`, or `/ask <question>` (restricted to `OWNER`, `MEMBER`, or `COLLABORATOR`).
- **Label trigger (on-demand):** Add the `review` label to a same-repo PR (runs `/review` only; fork PRs are ignored, and `pull_request` triggers never fire on `[DIRK]` literature issues).

### Option B — Local full-repo Antigravity (`agy`) PR reviewer

Reviews PRs opened by **either Hermes or Antigravity** with full local repo context, strictly read-only, posting native GitHub inline review threads (`event: "COMMENT"` only — never approves or merges, strictly rejects `@`-handles, and routes any outside-diff findings into the review summary body).

- **One-line manual trigger in Antigravity chat (or `agy` CLI):**
  > Run `scripts/workflows/review_pr.py` via `run_workflow` with `pr=<N>`, `post=True`, `dry_run=False`.

  *(Set `dry_run=True` or `post=False` to inspect the validated review payload without posting to GitHub.)*

- **Standalone CLI (`scripts/review_pr.py`):**

  ```bash
  # Fetch PR metadata, category classification, cross-check files, and diff
  uv run python scripts/review_pr.py fetch --pr 190 --format markdown

  # Validate a structured review JSON against the PR diff without posting
  uv run python scripts/review_pr.py post --pr 190 --review-json review.json --dry-run
  ```

---

## Behavioral & Model-Tier Evaluation (`eval_harness.py` + `model_tier_eval.py`)

`scripts/workflows/eval_harness.py` runs isolated, read-only deterministic evaluations (30 golden scenarios across `dirk`, `otto`, `otto_questions`, `archie`, `rey`, `graude`, `stan`, and `agnes`) in two modes:

### 1. Model-tier stability benchmark (`mode="model_tier"`)

Compares candidate model tiers (`inherit`, `flash`, `flash_lite`, `pro`) across all seven active pipeline stages (`dirk`, `otto`, `otto_questions`, `archie`, `rey`, `stan`, `agnes`) and writes a timestamped JSON report under `experiments/model-tier-stability/data/` (never overwriting the protected Dec 2026 baselines `mutation_benchmark_results.json` or `replay_summary.json`).

- **Inspect plan or validate reports from the terminal (zero LLM calls):**
  ```bash
  # Dry-run plan across all 7 stages
  uv run python scripts/workflows/model_tier_eval.py --dry-run --ref origin/main --models inherit,flash,flash_lite --trials 3 --format markdown

  # List configured stages, current stage_models.yaml tiers, and scenario counts
  uv run python scripts/workflows/model_tier_eval.py --list-stages

  # Validate a saved report JSON
  uv run python scripts/workflows/model_tier_eval.py --validate-report experiments/model-tier-stability/data/mutation_benchmark_results.json
  ```

- **Run live via Antigravity (`run_workflow`):**
  > Run `scripts/workflows/eval_harness.py` via `run_workflow` with `mode="model_tier"`, `ref="origin/main"`, `models=["inherit", "flash", "flash_lite"]`, `trials=3`, `write_output=True`.

  *(Set `dry_run=True` to verify the plan inside `run_workflow` without spawning agents. Always cite the saved report under `experiments/model-tier-stability/data/` when updating `scripts/workflows/stage_models.yaml` — see `experiments/model-tier-stability/README.md`.)*

### 2. A/B agent-harness PR evaluation (`mode="ab"`, default)

Compares `base_ref` (default `origin/main`) vs `head_ref` for agentic-harness PRs:

> Run `scripts/workflows/eval_harness.py` via `run_workflow` with `mode="ab"`, `base_ref="origin/main"`, `head_ref="origin/<branch>"`, `pr_number=<N>`, `post=False`.
