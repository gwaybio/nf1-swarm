# Weekly MCP retrieval benchmark

Monday 06:17 UTC or manual dispatch only. No LLM, external resolver,
issue creation or baseline updates. This measures fixed query plans through
`scripts/mcp_oracle.py` over stdio, not natural-language interpretation.

## v3 scope — human question review complete

The PI closed the v3 human review on 2026-12-24. The 22-question v3 set
(`NF1-001`–`NF1-022`) has 36 active checks. NF1-022 covers four available
comparisons, not the full history of statin translation. Two previously unscored
source targets are preserved in `deferred/NF1-022.json` outside the runner. The
earlier preview was 4/6 for this chain. The changed denominator is not a retrieval
improvement. Do not require new papers to complete v3 or compare the two runs as
a trend.

Question review is distinct from signed source-level verification for CI.
No new source attestations are implied. Do not alter an approved target when
its evidence disappears: that remains a failure.

## Assertion & RRF tool coverage (`NF1-023`–`NF1-027`, pending PI review)

In addition to `search_claims` and `resolve_entity`, `run_benchmark.py` now
supports and scores five Assertion and hybrid RRF MCP Oracle tools:

- `list_assertions` (`NF1-023`): checks verdict/status filtering and expected
  Assertion presence (`A0004` under `verdict="established"`).
- `get_assertion` (`NF1-024`): checks Assertion lookup, verdict/status, held-out
  `answer_token` in `statement`, and cited claim/role/PMID provenance (`A0001`
  citing `C0013` as `supports` and `C25180` as `challenges`).
- `get_assertions_for_entity` (`NF1-025`): checks 2-hop `CITES_CLAIM ->
  HAS_SUBJECT|HAS_OBJECT` entity-to-Assertion traversal (`CHEBI:90227` ->
  `A0001`, `MONDO:0012669` -> `A0004`).
- `get_dependent_assertions` (`NF1-026`): checks reverse Claim-to-Assertion
  dependency lookup and argumentative roles (`C0013` and `C25180` -> `A0001`).
- `search_claims_rrf` (`NF1-027`): checks H8 fused lexical + semantic + graph
  PPR + entity/sibling RRF top-10 retrieval (both free-text and entity-guided
  queries), optional citation (`paper`), and held-out `answer_token`.

Summary metrics now report `rrf_recall@10`, `rrf_mrr@10`, and
`assertion_accuracy` alongside the existing `recall@10`, `mrr@10`,
`entity_accuracy`, `citation_fidelity`, and `quote_fidelity`.

**Ready for PI promotion to `questions/approved/`:** all 27 files in
`questions/pending/` (`NF1-001`–`NF1-022` from v3 plus `NF1-023`–`NF1-027` for
Assertion & RRF coverage) currently carry `review: null`. Promoting verified
candidates to `questions/approved/` (with human `review` metadata and CODEOWNERS
approval) activates scored weekly runs in `.github/workflows/weekly-mcp-benchmark.yml`.

## Review a candidate

1. Read a file in `questions/pending/`. These are provisional targets drawn
   from accepted claims and graph seeds, not independent ground truth.
2. Check the original paper by PMID, including the population, endpoint,
   publication date, context and exact quote. For entities, verify the
   namespace and ID against the ontology. Resolve ambiguous wording before
   approval. NF1-004 deliberately queries both labels. Check that the query
   is fair; do not tune the target to match today's ranking.
3. Only after human verification, move the file unchanged in name to
   `questions/approved/` and replace `review: null` with an object containing
   `reviewer` (human name), `reviewed_at` (YYYY-MM-DD) and `source` (source
   URL and passage or ontology locator). Submit for human code-owner review.
   Metadata validation cannot authenticate a reviewer. Enforcing code-owner
   approval requires repository branch protection; do not auto-approve.
4. Keep IDs stable. Re-review substantive edits. Never regenerate expected
   quotes from the live corpus during a run.

## v3 review crosswalk

Before the first approved baseline, pending questions were renumbered in tier
order. v2 001–013 and 016 retain their numbers. 002 now pairs homology with
direct biochemical activity. v2 015 → 014; 018–020 → 017–019; 014 → 021;
017 → 022. New 015 asks for the trial code and 020 asks for the criterion
year separately from 013. Do not compare v2 and v3 by bare ID.

`answer_token` checks a held-out fact in the retrieved claim text, not model
reasoning. For 002, 015 and 020 the expected token is excluded from the
query. Check the original paper before approving: the stored quote alone
may not establish the trial name or full diagnostic criterion.

## Run from repository root

```bash
uv sync --locked --extra dev --extra ladybug --extra mcp
.venv/bin/python -m pytest -q benchmarks/mcp-oracle/test_benchmark.py
.venv/bin/python scripts/build_ladybug.py --fts
.venv/bin/python benchmarks/mcp-oracle/run_benchmark.py --preview --output benchmark-results/preview
.venv/bin/python benchmarks/mcp-oracle/run_benchmark.py
```

The default scores approved cases only. An empty set reports NOT SCORED
(exit 0, no graph required). Manual preview runs pending only; mismatches
are informational. Broken inputs or transport fail either mode. An approved
mismatch fails the weekly job, not PR CI. Reports are `summary.md` and
`report.json` (90-day Actions artifact), including commit, arguments,
ranked IDs, checks and timings. Use a clean checkout for comparisons.

Tier 1 checks foundations (including IRA1 similarity and both pNF labels).
Tier 2 uses focused scientific questions. Tier 3 replays ordered, independent
milestone queries, not autonomous reasoning. A question passes only when all
its checks pass. Check counts include repeated targets in distinct questions.

For each tier 3 milestone verify the year, study design, assay, ECO type,
claim-level strength and interpretation against the source and the repository
`scientific-governance/scientific-claim-rules/evidence_rubric.yaml`. Null assay
means not annotated, not that no measurement was made. A recorded assay is
checked verbatim. The rubric grades individual claims, not whether an entire
mechanism is established. Do not infer a causal history from dates alone.

The runner repeats tier 3 claim searches at minimum strengths 3 and 4. It
checks every result meets the filter, and reports how many target claims
remain in the top ten. Excluded targets are not regressions. The filtered
calls do not enter the main rankings or latency. Review interpretations by
hand: the runner does not grade prose or independently validate study quality.

Pending PMID-only milestones are checked against accepted primary source IDs.
They count against chain completeness but not retrieval recall. Once a paper
appears, select and review its precise claim, quote, grade and assay before
approving the chain. No placeholder milestone can be approved.

Each scored search has one target. Recall@10 is the fraction found; MRR@10 averages
reciprocal rank with zero for misses. Citation and exact quote agreement are
conditional on hits. A dated query checks every returned row against its
inclusive publication cutoff; missing dates fail. Entity accuracy uses the
first result only. Median latency excludes graph build and MCP startup.
Rank drift within the top ten is reported, not gated. A mismatch alone is
not proof of degradation; compare like-for-like approved runs and inspect
changes to the graph and answer key. Historical comparisons are not automated.
