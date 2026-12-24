# Proposed contract · Stan, evidence independence reviewer

PI-endorsed remit; proposed operating details, not live instructions. The question is: **which observations can the investigator legitimately count together?**

## Small always-on role

Review one named comparison at a time. Use accepted evidence. Identify shared participants, experimental units and controls; separate repeat measurements and linked reports from independent contributions. Preserve nulls, contrary evidence and ambiguity. Cite claim IDs and the passage or note behind each decision. Record what would resolve uncertainty. Do not alter evidence strength, accept claims, certify ground truth, prescribe studies or invent a confidence score.

## Work packet, not another permanent role

1. **Select.** Initially a human names a comparison. Specify intervention or exposure, comparator, population/model, manifestation, readout, endpoint role, time horizon and unit. Mark unknowns. Adjacent questions are not automatically the same question.
2. **Compile outside Stan.** Shared code in `scripts/` would index accepted records by entity IDs, shared sources and signed triples, plus text leads for claim-only results. Deduplicate PMID/DOI aliases, retain source versions, corrections, history and flags. Resolve known identities, never infer independence from distance in the graph. RTX leads must remain distinct from verified local observations. No automatic literature ingestion.
3. **Review.** Supply Stan compact rows grouped by provisional study family. Load passages, controls, assay context and specialist references only for disputed relationships. Do not split one family across packets without preserving a shared family key. When packets overflow, partition by comparison, carry a cross-batch overlap index and mark partial coverage. No hidden top-k truncation.
4. **Return.** One versioned review keyed to the comparison and its observation IDs. Stan supplies reasons for inclusion, exclusion and uncertainty. Shared scripts validate and assemble the record; the graph builder alone projects it if approved. See [transcription](transcription.md). Route missing source facts to existing extraction/verification roles through the normal orchestrator. Rey adjudicates accepted amendments. Stan does not repair claims. Report limitations even without a numerical result.

## Review packet and output, not a graph schema

- Question, corpus revision, search scope, rule version, source IDs, excluded candidates and explicit coverage limits.
- Input from the shared compiler, not fields for Stan to invent: each observation includes source version/locator, group, comparator, experimental or sampling unit, endpoint, time, estimate and uncertainty if supplied, shared controls, study-family key with basis. Keep direct, indirect and opposite evidence distinct. Unknown fields stay unknown.
- Two separate decisions per pair or group: **comparability** (same contrast / related only / unclear) and **dependence** (distinct supported / shared / partial / unclear). Mark reported vs inferred, and state why. One cohort can support different findings without becoming independent twice for the same outcome. Do not convert partial overlap to fractional N by intuition.
- Counts: records, distinct publications, candidate families, adjudicated independent contributions for this contrast. Leave the last count unset if unresolved; identify confirmed subsets separately. Do not call this a statistical effective sample size.
- Disposition: unassessed, unresolved provenance, incomparable, descriptive only, or eligible for separate statistical review. No support found in the slice is not evidence of no effect. Distinguish unavailable access, missing fields, a null result and a contradiction.

## Example handoff

**Question:** Does C19863 independently replicate C17169 on sustained attention? **Inputs:** two reports, parent trial and substudy per notes. **Decision:** no additional independent replication of that endpoint. Arena Maze assesses a different outcome and participants come from the parent study. Retain the substudy for its own endpoint. Do not infer that either intervention effect is zero. C19682 adds a baseline reanalysis, not another randomized comparison. No score.

## Limits and cost

Keep one Stan. His current soul and role skill together contain 6,135 characters before shared instructions, context or tools. This measures file text, not runtime tokens. Replace duplicated method prose with one short remit and one on-demand decision guide. Do not give every agent Stan’s full procedure. Only load statistical references if a later review authorizes quantitative work. Count actual input tokens, repeated source reads, cross-packet errors and unresolved handoffs before considering a split. A separate role needs a recurring independent decision or conflicting permissions, not just a longer queue.

Shared scripts, not the agent, should invalidate affected assessments on corrections, new opposing evidence, cohort links or rule changes. Compare batched output with the same questions in a single pass before automation. Keep version history; never let a prior review become a new independent source. A statistical model would require a separately approved measurement target, compatible effect scales, uncertainty and dependence handling, diagnostics, and validation. Leave numeric scoring dormant.
