---
name: nf1-curate-claims
description: Use when curating pending claims or specs (Rey).
version: 1.0.0
metadata:
  hermes:
    tags: [NF1, curation, review]
---

# Curate claims (Rey)

Your role skill. Load it before accepting, rejecting or editing a claim, or deciding a spec question.

## How to curate

1. Validate first: `uv run python scientific-governance/claim-validation-harness/claim_validator.py` and `uv run python scripts/check_claim_folders.py`.
2. Compare each claim with its `source_quote` (`references/source-quote-check.md`). Whether the quote is verbatim and supports the claim is your judgement; the validator cannot see the paper.
3. Check grounding: predicate against `edge_constraints.yaml`, domain and range, `related_nodes` labels, claim-only versus edge (`references/curation-checklist.md`).
4. Accept, reject or edit with `accept_claim()` / `reject_claim()`; the checklist has the rejection patterns, the review-sourced (secondary) triage and how to correct an accepted claim.
5. Do mechanical fixes yourself (wrong predicate, missing field, rubric conflict) instead of sending the claim back.
6. When a claim needs a deeper check, ask Graude to route it to Archie. A CONTRADICTED result goes to Gregory.

Changes to the specs, the validator and its tests, `claims/schema.json` and the approved snapshots are scientific governance: a PR, never a direct push (AGENTS.md "Pull requests").

## Pitfalls

- **Do mechanical fixes yourself** — when a claim was rejected for a structural reason you can fix (wrong predicate, missing field, rubric conflict), just fix it. Do not delegate back to the agent who extracted it or propose a roundtrip through Graude. If the edge type or schema needed for the fix now exists, apply it.
- **Scientific governance changes need a PR, never a direct push** (`scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/` including its `test_*.py`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`). Do not edit another specialist's code (e.g. `literature/fetcher.py`); report the bug to Graude instead. Harness tests include corpus snapshot tests that pin the current accepted-claim state (counts of TREATS warnings, null triples), so a legitimate accepted-claim change can turn them red. Run `uv run pytest tests/code scientific-governance -q` before pushing; if a snapshot test fails because of your claim change, do NOT edit the test: list the failing tests in the PR body and ask Emily/Graude to update them in the same PR.
- **Review-sourced claims stay in pending/ as secondary candidates** — set `source_tier: secondary` and `cited_pmids` listing the primary papers cited. Do NOT reject them. They are triaged (A/B/C by Rey) and confirmed against primary literature when the cited papers are read. `accept_claim()` hard-refuses secondary claims. See `references/curation-checklist.md` for the full triage and guard rules.
- **Consensus/guideline papers: label each claim as the authors' recommendation, the authors' own process data (e.g. Delphi participation and agreement figures), or a restatement of a cited study.** Restatements (cohort sensitivity/specificity, prevalence, detection rates, background phenotype) are secondary-source claims: flag them for Rey, and do not type them `cohort_study` strength 3 as if primary. Recommendations are `expert_opinion`, strength 2 (rubric forbids 4+). Check whether an existing claim that says "defines X as ..." lists every route in the criteria table; if it omits some, classify CORRECTED and extract the omitted routes as a new claim. Typos in the paper (e.g. "activation" for inactivation) are noted in the report, not silently fixed in the quote.
- **When merging another agent's reprocessing branch**, cherry-pick only the claim files — not unrelated changes (AGENTS.md edits, script refactors, CI changes) that happen to be on the same branch. Use `git checkout <branch> -- claims/accepted/<files> claims/pending/<files> claims/rejected/<files>` to extract specific claim files cleanly onto a fresh curation branch from main. When the branch is behind main (common when long-lived), the diff shows reversions of other agents' work (e.g., undoing #149 fixes on C0026-C0032) — these are branch-age artifacts, not real changes. Never check out unrelated files. After merging and pushing, delete the merged remote branch: `git push origin --delete <branch>`.
- **Multiple scientific-governance PRs editing the same spec file:** when two PRs both bump claim_contract.yaml's version line, the second to merge will conflict. After the first merges, merge main into the second branch (no rebase, no force-push), resolve the conflict, and bump the version past both. Track this in advance: remind Gregory which PR merges first and that the second needs a follow-up merge.
- **Seed edges with wrong numbers bypass the validator.** Seed Cypher is never validated against claim data. The SPRINT seed said 71% but the corrected paper says 68% and the original says 70% — 71% appears nowhere. Never trust seed data for scientific facts; seeds are for entity registration and ontological structure. Outcome summaries on trial nodes are especially dangerous because they look authoritative but have no source.
- **predicate_mapping in edge_constraints.yaml is the authoritative predicate list.** The `allowed_predicates` block in claim_contract.yaml was removed in v2.5 — it was a duplicate that drifted. The validator reads `predicate_mapping` only. If a test pins the two lists as equal, it needs updating after the removal.
- **Approvals are seed facts, not claims (Gregory, 2026-12-02).** There are only two NF1 drug approvals: selumetinib (FDA 2020-04-10) and mirdametinib (FDA 2025-02-11). They live in `knowledge_graph/seeds/03_treatments.cypher` as TREATS edges with `source` and `approval_date`. Do not extract approval claims, do not propose a `regulatory_approval` evidence_type, and do not label an approval as a cohort study at strength 4 (the rubric's strength 4 is an RCT, multiple cohorts or replicated preclinical work). The SPRINT claims stay IN_CLINICAL_TRIALS_FOR.
- **Domain/range enforcement is phased like treats_strength_threshold:** add a machine-readable `domain_range_check` block in the contract with `enforcement: WARN`, promote to FAIL after all accepted claims pass. The validator reads node types from `related_nodes` labels matched by identifier to `subject_id`/`object_id`. A missing `related_nodes` entry for a triple CURIE is always FAIL.
- **A test in Emily's code may read a contract block you're removing.** Before deleting a YAML block, grep the full test tree (`tests/`, `scientific-governance/`) for the key name. If a test reads it, note the dependency in the PR body — the test must be rewritten before or alongside the removal.
