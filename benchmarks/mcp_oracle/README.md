# Weekly MCP retrieval benchmark

Monday 06:17 UTC or manual dispatch only. No LLM, external resolver, Neo4j,
issue creation or baseline updates. This measures fixed query plans through
`scripts/mcp_oracle.py` over stdio, not natural-language interpretation.

## Review a candidate

1. Read a file in `questions/pending/`. These are provisional targets drawn
   from accepted claims and graph seeds, not independent ground truth.
2. Check the original paper by PMID, including the population, endpoint,
   publication date, context and exact quote. For entities, verify the
   namespace and ID against the ontology. Resolve ambiguous wording before
   approval (especially NF1-004: phenotype vs disease). Check that the query
   is fair; do not tune the target to match today's ranking.
3. Only after human verification, move the file unchanged in name to
   `questions/approved/` and replace `review: null` with an object containing
   `reviewer` (human name), `reviewed_at` (YYYY-MM-DD) and `source` (source
   URL and passage or ontology locator). Submit for human code-owner review.
   Metadata validation cannot authenticate a reviewer. Enforcing code-owner
   approval requires repository branch protection; do not auto-approve.
4. Keep IDs stable. Re-review substantive edits. Never regenerate expected
   quotes from the live corpus during a run.

## Run from repository root

```bash
uv sync --locked --extra dev --extra ladybug --extra mcp
.venv/bin/python -m pytest -q benchmarks/mcp_oracle/test_benchmark.py
.venv/bin/python scripts/build_ladybug.py --fts
.venv/bin/python benchmarks/mcp_oracle/run_benchmark.py --preview --output benchmark-results/preview
.venv/bin/python benchmarks/mcp_oracle/run_benchmark.py
```

The default scores approved cases only. An empty set reports NOT SCORED
(exit 0, no graph required). Manual preview runs pending only; mismatches
are informational. Broken inputs or transport fail either mode. An approved
mismatch fails the weekly job, not PR CI. Reports are `summary.md` and
`report.json` (90-day Actions artifact), including commit, arguments,
ranked IDs, checks and timings. Use a clean checkout for comparisons.

Each search has one target. Recall@10 is the fraction found; MRR@10 averages
reciprocal rank with zero for misses. Citation and exact quote agreement are
conditional on hits. A dated query checks every returned row against its
inclusive publication cutoff; missing dates fail. Entity accuracy uses the
first result only. Median latency excludes graph build and MCP startup.
Rank drift within the top ten is reported, not gated. A mismatch alone is
not proof of degradation; compare like-for-like approved runs and inspect
changes to the graph and answer key. Historical comparisons are not automated.
