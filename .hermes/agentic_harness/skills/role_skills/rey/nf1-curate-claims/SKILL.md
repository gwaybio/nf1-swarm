---
name: nf1-curate-claims
description: Use when curating pending claims or specs (Rey).
version: 1.2.0
metadata:
  hermes:
    tags: [NF1, curation, review]
---

# Curate claims (Rey)

Your role skill. Load before accepting, rejecting, or editing claims, or deciding spec questions.

## How to curate

1. **Validate first:** Run `claim_validator.py`, `check_cited_pmids.py`, and `scripts/check_claim_folders.py`.
2. **Check `source_quote`:** Confirm the quote is verbatim and supports `claim_text` without overclaiming (`references/source-quote-check.md`).
3. **Check grounding & metadata:** Verify predicate/domain/range against `edge_constraints.yaml` (`predicate_mapping` is authoritative), `related_nodes` labels (unique CURIEs, non-empty for claim-only), `knowledge_level` against claim wording, and any `literature_history` entry Dirk added. Spot-check 3–5 variant normalizations against NCBI Variation Viewer or Mutalyzer when variant-bearing claims arrive.
   - Require result-specific attribution, not just quote containment. Check the named contrast, outside-quote anchors, trial role and possible swaps. Refer uncertainty to Archie via Graude. An empty retrieval must be checked against all same-paper records (including quotes and claim-only evidence) or marked incomplete. Judge the requested result, not unrelated omissions. Distinguish unsupported assertions from unresolved ambiguity, missing grounding, grade errors and separately quotable results. Fix unambiguous labels and grades directly; route splits to Dirk and ambiguous identities to Otto via Graude. Notes cannot rescue an unquoted result.
4. **Accept, reject, or fix:**
   - Use `accept_claim()` / `reject_claim()` in `scripts/reserve_claim_id.py` (dates from `date +%F`). Never hand-assign `C####`/`R####` IDs. `rejection_class` (`structural` or `biological`) and `reason` live on the `rejected` event only.
   - Do mechanical fixes yourself (predicate, missing field, rubric conflict, `related_nodes` label) instead of bouncing back.
   - For claim-only curation commits, `claim_validator.py`, `check_cited_pmids.py`, and `check_claim_folders.py` are sufficient (do NOT run `pytest` on every claim-only commit — CI runs `pytest` on `main`).
5. **Archie verification:** Ask Graude to route disputed claims to Archie. A `CONTRADICTED` verdict goes to Gregory. When Archie reports `SUPPORTED` in an issue comment, append `{"event": "verified", "date": "<Archie's date>", "agent": "archie"}` to `curation_history` at curation.

## Batch closure

Before declaring a batch complete reconcile the original pending IDs with the actual committed dispositions. For machine handoffs run `uv run python scripts/check_review_batch.py ID1 ID2 < decisions.json` with IDs from the assignment, not the output. Temporary JSON array: one `{"id":"ID1","decision":"accept","reason":"source and context agree"}` per ID, decision `accept` or `reject`. Missing, malformed or held results block completion, not valid individual decisions. Report outstanding IDs to Graude. This checks coverage only; never infer acceptance from exit status or use it to bypass the validator.

## Pitfalls

- **Secondary claims (`claims/secondary/`):** Skip `source_tier: secondary` (`ECO:0000033`, strength ≤ 2, `cited_pmids`) during batch curation — `accept_claim()` hard-refuses them. Do not reject them; they are excluded from graph/README stats.
- **Consensus/guideline papers:** Adopted recommendations are `ECO:0000034` (strength ≤ 2); restatements of cited studies are secondary; Delphi/survey process stats are not biology claims (reject as `structural`).
- **Drug approvals are seed facts, not claims:** Selumetinib and mirdametinib approvals live in `knowledge-graph/seeds/03_treatments.cypher`. Do not accept approval claims or invent a `regulatory_approval` evidence type.
- **Scientific governance needs a PR:** Never direct-push to PR-only paths (`AGENTS.md`). On a governance/spec PR, run `uv run pytest tests scientific-governance -q` and grep `tests/` + `scientific-governance/` before removing any YAML block. Do not edit other specialists' code; report bugs to Graude.

## Optional Escalation: Assertion Tie-Breaker (Stan vs. Agnes Disagreement)

**ONLY when explicitly escalated by Graude** after an unresolved Stan–Agnes disagreement (past 1 return round) on a draft Assertion: audit the disputed Assertion against its cited claims and issue the binding curation decision — accept via `scripts/reserve_assertion_id.py` (after validating with `scientific-governance/claim-validation-harness/assertion_validator.py`), reject, or escalate to Gregory Way. Do not proactively curate routine Assertions; Agnes owns routine Assertion curation.

## On-demand references
- `references/curation-checklist.md` — routine curation decision patterns, `accept_claim()`/`reject_claim()` usage, secondary triage, accepted-claim corrections.
- `references/spec-and-reprocessing.md` — load ONLY when writing spec PRs, merging reprocessing branches, handling history rewrites, or checking seed/schema rules.
- `references/source-quote-check.md` — verbatim quote verification rules.
