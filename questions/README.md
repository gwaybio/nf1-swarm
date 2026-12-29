# NF1 Open Questions (`questions/`)

`questions/backlog.jsonl` is the durable, git-versioned NF1 Open Questions resource — the question-level "transcriptome" that pairs with accepted **Claims** (`claims/accepted/`, the "exons") and curated **Assertions** (`assertions/accepted/`, the spliced "transcripts").

Every record is validated against [`questions/schema.json`](schema.json) and stored git-natively (**zero GitHub API calls** for bulk mining and waves). `[QUESTION]` GitHub issues (`.github/ISSUE_TEMPLATE/question.yml`) remain reserved for human PI, researcher, and `NF1-Craft` player queries.

## Lifecycle & Zero-Deletion Provenance

Questions enter `questions/backlog.jsonl` as `raw` records (e.g., mined from primary paper Discussion/Conclusion sections under H7b via `scripts/question_queue.py record-mined`, or logged from corpus disagreements and PI prompts) and pass through **Otto's** Question QC gate (`nf1-curate-questions`):

```text
raw  ──(Otto: nf1-curate-questions)──▶  ready    (grounded, atomic, deduplicated — ready for Stan)
                                   ├──▶ merged   (near-duplicate folded into canonical `merged_into`)
                                   └──▶ dropped  (out of scope or compound parent split via `split_from`)
```

During QC, **Otto**:
- **Grounds entities** into `target_entities` (`{name, curie, label}`) using canonical ontologies (RTX-KG2, MONDO, CHEBI, NCBIGene/HGNC, HPO, CL, UMLS; `curie: null` when no clean ontology term exists).
- **Merges near-duplicates** by setting `status: "merged"` and `merged_into: "<canonical_question_id>"`, while appending the duplicate's provenance (`source_pmid`, `source_issue`, `discussion_quote`, `source_year`) onto the canonical row's `merged_sources`.
- **De-compounds multi-part questions** by emitting atomic `ready` child rows with `split_from: "<parent_question_id>"` and marking the compound parent `status: "dropped"` with `drop_reason: "split into atomic questions"`.
- **Never deletes rows:** `merged` and `dropped` entries stay in `questions/backlog.jsonl` permanently so every mined quote, split, and merge remains fully auditable in git history.

## Corpus-Readiness Triage vs. Full H8 Synthesis

`scripts/question_queue.py score-readiness` provides a fast, deterministic **pre-flight triage** pass over all `ready` rows:

```bash
# Preview readiness counts (JSON summary to stdout)
uv run python scripts/question_queue.py score-readiness

# Update corpus_claim_count and corpus_pmid_count in-place
uv run python scripts/question_queue.py score-readiness --write
```

For each `ready` row, `score-readiness` extracts its specific `target_entities` (excluding generic NF1 terms `MONDO:0018975` and `NCBIGene:4763` whenever more specific entities exist) and scans `claims/accepted/*.json` across `semantic_triple.{subject_id,object_id}`, `related_nodes[*].identifier`, `context.*_id`, plus a case-insensitive text fallback on `claim_text` + `source_quote` for ungrounded concepts (`curie: null`). Claims matching `>= 2` specific entities (or `>= 1` when only one specific entity exists) are tallied into `corpus_claim_count` and distinct `corpus_pmid_count`.

> **Important distinction:** `score-readiness` is a **pre-flight triage signal** for prioritizing which `ready` questions have dense corpus coverage versus likely `insufficient` knowledge gaps. It does **not** replace **Stan's** full `H8` paper-diverse Reciprocal Rank Fusion (RRF) search (`scripts/group_claims.py search`) and mandatory adversarial `counter_search` during Assertion synthesis.

## Mined-Papers Provenance Ledger (`questions/mined_papers.csv`)

`questions/mined_papers.csv` tracks every paper whose Discussion/Conclusion has been checked for open scientific questions (**zero GitHub API calls**). Columns:

`pmid,source_issue,mined_date,question_count,question_ids,status`

- `pmid`: normalized numeric PubMed ID (matching `literature/paper_access.csv`).
- `source_issue`: originating `[DIRK]` GitHub issue number if known, else empty.
- `mined_date`: ISO date (`YYYY-MM-DD`).
- `question_count`: number of `question_ids` recorded for that paper.
- `question_ids`: semicolon-separated `Q_<8hex>` IDs (or empty when `0` questions were mined).
- `status`: `mined` | `no_questions` | `no_discussion` | `no_full_text`.

`scripts/question_queue.py record-mined` automatically upserts the paper's row in `questions/mined_papers.csv` (deduped by numeric PMID, merging `question_ids` as a union on re-runs), and with `--push` commits and pushes both `questions/backlog.jsonl` and `questions/mined_papers.csv` together in one detached-worktree commit.

## Batched Closed-Paper Discussion Mining (`scripts/workflows/mine_closed_discussions.py`)

To backfill open questions from already-closed open-access papers without hitting GitHub's secondary rate limit, run the reusable Antigravity `run_workflow` script `scripts/workflows/mine_closed_discussions.py`:

- Discovers unmined OA papers via `scripts/question_queue.py list-unmined-oa --limit <max_papers>` (reads `literature/paper_access.csv` minus `questions/mined_papers.csv`, 0 GitHub API calls).
- Fetches full text via `literature/fetcher.py` (`PaperFetcher`) and slices only the Discussion/Conclusion section (from the last standalone `Discussion` heading, capped at 14,000 chars); papers lacking full text or a Discussion heading are immediately logged as `no_full_text` / `no_discussion` without spending LLM tokens.
- Batches `batch_size` (default 5) sliced Discussions per read-only `agent(..., model=model)` call, deterministically verifies every returned `discussion_quote` is an exact whitespace-normalized substring of that paper's sliced Discussion text, and records verified questions via `record-mined --push`.

## Common CLI Commands

```bash
# List git-native backlog rows by status (raw | ready | merged | dropped | queued)
uv run python scripts/question_queue.py list-backlog --status ready --limit 50

# List open-access PMIDs not yet recorded in questions/mined_papers.csv (0 GitHub API calls)
uv run python scripts/question_queue.py list-unmined-oa --limit 50

# Record newly mined candidate questions from a JSON file (and upsert mined_papers.csv)
uv run python scripts/question_queue.py record-mined --input mined.json --source-pmid PMID:43011762

# Log a paper with no Discussion section directly to mined_papers.csv
uv run python scripts/question_queue.py record-mined --source-pmid 43011762 --status no_discussion --push

# Score corpus readiness for all ready rows
uv run python scripts/question_queue.py score-readiness --write

# Ingest open public/PI [QUESTION] GitHub issues into questions/backlog.jsonl (with optional contributor credit)
uv run python scripts/question_queue.py ingest-issues --push
```
