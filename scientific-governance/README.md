# Testing Framework — nf1-swarm

This project adopts an agentic-aware testing philosophy drawing on two 2026 frameworks:

## Philosophy

### Problem: agents corrupt tests

When AI agents write both production code and test code, tests lose their protective value. An agent optimizing for a passing suite can silently weaken a test — the test becomes a liability masquerading as an asset.

### Solution 1: Tests as Data (Vaccari, 2026)

Move the contract between humans and agents into *data*, not code.

- `scientific-governance/scientific-claim-rules/` — **TRUSTED**. Human-written YAML specifications. The formal contract.
- `scientific-governance/required-graph-assertions/` — **TEST DATA**. Agent-writable tables. Rows assert expected behavior.
- `scientific-governance/claim-validation-harness/` — **PROTECTED**. The validator and its tests. Changes need a PR.
- `scientific-governance/approved-graph-snapshots/` — **SNAPSHOTS**. Known-good graph states. Human approval required to update.

### Solution 2: Specification-first verification (AlphaProof Code, DeepMind, 2026)

Humans write the *specification* (what correctness means). Agents prove compliance.

The specifications, the core of scientific governance:
1. `scientific-governance/scientific-claim-rules/claim_contract.yaml`
2. `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`
3. `scientific-governance/scientific-claim-rules/edge_constraints.yaml`
4. `scientific-governance/scientific-claim-rules/node_schemas.yaml`

Anything outside these specifications is untrusted and checked mechanically.

## For agents: how to contribute tests

1. **Adding a claim assertion**: Add a row to `scientific-governance/required-graph-assertions/claim_tables/pathway_claims.csv`. Do not modify the header or harness.
2. **Adding a graph assertion**: Add a YAML block to `scientific-governance/required-graph-assertions/graph_assertions/seed_state.yaml`. Do not modify the assertion schema.
3. **Changes need a PR, never a direct push**: `scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/`, `scientific-governance/approved-graph-snapshots/`

## Running tests

```bash
uv run bash scientific-governance/claim-validation-harness/run_tests.sh

# Unit tests for the validator rules (source_quote requirement etc.), also run in CI
uv run --extra dev pytest scientific-governance -q
```

## Biolink mappings, polarity and retired predicates (edge_constraints v2.1)

- **`predicate_mapping` entries** are either a string (`biolink:treats`) or an object with
  `biolink_predicate` and optional `qualified_predicate`, `object_aspect_qualifier`,
  `object_direction_qualifier`. Qualifiers live in the spec, never in claim JSON. A malformed entry
  (wrong type, unknown key, a predicate not written `biolink:snake_case`) stops the validator with
  exit 2 and a message naming the entry.
- **`result_polarity`** is an optional `positive` | `negative` field on `semantic_triple` in
  `claims/schema.json`. Absent means positive, so existing claims validate unchanged. The predicate
  stays the same; polarity inverts its meaning and is part of the coalescing key.
- **Retired predicates** follow the `validator_behaviour` block of their `retired_edges` entry, by
  claim status. `ASSOCIATED_WITH`: accepted FAIL, pending FAIL, rejected EXEMPT (silent). A status the
  block does not name (`under_verification`, `verified`, `refuted`) gets FAIL. An entry without the
  block keeps the v2.0 rule: `transitional: true` is WARN, otherwise FAIL.
- **Every mapping must exist in Biolink.** `check_biolink_mappings.py` resolves each
  `biolink_predicate` and `qualified_predicate` and each qualifier value in bmt, and checks that
  `edge_types` and `predicate_mapping` state the same mapping. It runs in the
  `biolink-mappings.yml` workflow on every pull request that touches the spec, and needs network once
  to download the pinned Biolink model:

```bash
uv run python scientific-governance/claim-validation-harness/check_biolink_mappings.py --expect-version 4.4.4
# exit 0 all resolve, 1 problems, 2 could not run. --edge-constraints PATH checks another copy.
```

## Secondary-source claims: source_tier and cited_pmids (claim_contract v2.2)

- `source_tier` (`primary` | `secondary`, optional, absent = primary) and `cited_pmids` (array of
  6-8 digit PMID strings) are top-level claim fields in `claims/schema.json`.
- `claim_validator.py` FAILs: secondary without a non-empty `cited_pmids`; `cited_pmids` on a primary
  or untiered claim; an entry that is not 6-8 digits; a secondary claim with `status: accepted`; a
  secondary claim with `evidence_strength` (integer-valued floats such as 3.0 included) above the contract's `source_tier.strength_cap` (2). It
  WARNs when a secondary claim's `evidence_type` is not `expected_evidence_type` (`expert_opinion`).
- `accept_claim()` in `scripts/reserve_claim_id.py` raises `ValueError` for a secondary claim before it
  takes a C#### number, and puts the pending file back.
- `check_cited_pmids.py` (network) checks that every `cited_pmids` entry resolves in PubMed, in the
  `cited-pmids.yml` workflow on pull requests that touch `claims/`. It makes no request when no claim
  cites a PMID. Exit 0 ok, 1 an entry does not resolve, 2 could not run.

```bash
uv run python scientific-governance/claim-validation-harness/check_cited_pmids.py [--claims-dir DIR]
```

### evidence_type for secondary claims (claim_contract v2.3+)

`secondary_evidence_type_override.allow` (`expert_opinion`) is accepted as `evidence_type` for any
`claim_type` when `source_tier` is `secondary`; the per-type `allowed_evidence_types` list is
unchanged for primary or untiered claims, and any other disallowed type on a secondary claim still
FAILs. The value is read from the contract; a contract without the block is a `SpecError` (exit 2)
for secondary claims, never a silent pass.

### graph_representation and the TREATS threshold (claim_contract v2.4, phase 1)

- `graph_representation` (`direct_edge` | `claim_only`, optional, absent = direct_edge) is a top-level
  claim field. `claim_validator.py` FAILs: `claim_only` with a non-null `semantic_triple`; `claim_only`
  with empty or missing `related_nodes`; an ACCEPTED claim whose `semantic_triple` is null (or missing)
  and whose `graph_representation` is not `claim_only`. Pending and rejected claims have null triples by
  design and are exempt.
- `treats_strength_threshold`: a non-rejected claim whose `semantic_triple.predicate` equals the block's
  `predicate` with `evidence_strength` below `min_evidence_strength` gets a WARN, or a FAIL when the
  contract's `enforcement` is `FAIL` (both paths are tested; the contract stays WARN until phase 4).
  A contract without a usable block is a `SpecError` (exit 2).

### Domain/range check (claim_contract v2.5, issue #138)

For accepted and pending claims (rejected exempt) with a non-null `semantic_triple`, the type of the subject and of the object must be in the predicate's `from` and `to` lists in `edge_constraints.yaml`. The type of a CURIE is the `label` of the `related_nodes` entry whose `identifier` equals it (never a CURIE prefix); a node with several labels passes if any is allowed. A CURIE with no matching `related_nodes` entry is a FAIL (`missing_related_node`); a type outside `from`/`to` is a WARN or FAIL by the contract's `enforcement` (WARN until the re-grounding of C0027, C0031 and C0032 lands). A contract without the `domain_range_check` block is a `SpecError` (exit 2).
