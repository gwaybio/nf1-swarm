# Testing Framework — nf1-swarm

This project adopts an agentic-aware testing philosophy drawing on two 2026 frameworks:

## Philosophy

### Problem: agents corrupt tests

When AI agents write both production code and test code, tests lose their protective value.
An agent optimizing for a passing suite can silently weaken a test — the test becomes a liability masquerading as an asset.

### Solution 1: Tests as Data (Vaccari, 2026)

Move the contract between humans and agents into *data*, not code.

- `scientific-governance/scientific-claim-rules/` — **TRUSTED**.
  Human-written YAML specifications.
  The formal contract.
- `scientific-governance/required-graph-assertions/` — **TEST DATA**.
  Agent-writable tables.
  Rows assert expected behavior.
- `scientific-governance/claim-validation-harness/` — **PROTECTED**.
  The validator and its tests.
  Changes need a PR.
- `scientific-governance/approved-graph-snapshots/` — **SNAPSHOTS**.
  Known-good graph states.
  Human approval required to update.

### Solution 2: Specification-first verification (AlphaProof Code, DeepMind, 2026)

Humans write the *specification* (what correctness means).
Agents prove compliance.

The specifications, the core of scientific governance:
1. `scientific-governance/scientific-claim-rules/claim_contract.yaml`
2. `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`
3. `scientific-governance/scientific-claim-rules/edge_constraints.yaml`
4. `scientific-governance/scientific-claim-rules/node_schemas.yaml`
5. `scientific-governance/scientific-claim-rules/assertion_contract.yaml`

Anything outside these specifications is untrusted and checked mechanically.

## For agents: how to contribute tests

1. **Adding a claim assertion**: Add a row to `scientific-governance/required-graph-assertions/claim_tables/pathway_claims.csv`.
   Do not modify the header or harness.
2. **Adding a graph assertion**: Add a YAML block to `scientific-governance/required-graph-assertions/graph_assertions/seed_state.yaml`.
   Do not modify the assertion schema.
3. **Changes need a PR, never a direct push**: `scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/`, `scientific-governance/approved-graph-snapshots/`

## Running tests

```bash
uv run bash scientific-governance/claim-validation-harness/run_tests.sh

# Unit tests for the validator rules (source_quote requirement etc.), also run in CI
uv run --extra dev pytest scientific-governance -q
```

## Biolink mappings, polarity and retired predicates (edge_constraints v2.1)

- **`predicate_mapping` entries** are either a string (`biolink:treats`) or an object with `biolink_predicate` and optional `qualified_predicate`, `object_aspect_qualifier`, `object_direction_qualifier`.
  Qualifiers live in the spec, never in claim JSON.
  A malformed entry (wrong type, unknown key, a predicate not written `biolink:snake_case`) stops the validator with exit 2 and a message naming the entry.
- **`result_polarity`** is an optional `positive` | `negative` field on `semantic_triple` in `claims/schema.json`.
  Absent means positive, so existing claims validate unchanged.
  The predicate stays the same; polarity inverts its meaning and is part of the coalescing key.
- **Retired predicates** follow the `validator_behaviour` block of their `retired_edges` entry, by claim status.
  `ASSOCIATED_WITH`: accepted FAIL, pending FAIL, rejected EXEMPT (silent).
  A status the block does not name (`under_verification`, `verified`) gets FAIL.
  An entry without the block keeps the v2.0 rule: `transitional: true` is WARN, otherwise FAIL.
- **Every mapping must exist in Biolink.**
  `check_biolink_mappings.py` resolves each `biolink_predicate` and `qualified_predicate` and each qualifier value in bmt, and checks that `edge_types` and `predicate_mapping` state the same mapping.
  It runs in the `biolink-mappings.yml` workflow on every pull request that touches the spec, and needs network once to download the pinned Biolink model:

```bash
uv run python scientific-governance/claim-validation-harness/check_biolink_mappings.py --expect-version 4.4.4
# exit 0 all resolve, 1 problems, 2 could not run. --edge-constraints PATH checks another copy.
```

## Secondary-source claims: source_tier and cited_pmids (claim_contract v2.2)

- `source_tier` (`primary` | `secondary`, optional, absent = primary) and `cited_pmids` (array of `PMID:` plus 6-8 digit strings) are top-level claim fields in `claims/schema.json`.
- `claim_validator.py` FAILs: secondary without a non-empty `cited_pmids`; `cited_pmids` on a primary or untiered claim; an entry that is not `PMID:` plus 6-8 digits; `evidence_type` other than `ECO:0000033` on a secondary claim, and `ECO:0000033` on a primary one; a secondary claim with `status: accepted`; a secondary claim with `evidence_strength` (integer-valued floats such as 3.0 included) above the contract's `source_tier.strength_cap` (2).
- `accept_claim()` in `scripts/reserve_claim_id.py` raises `ValueError` for a secondary claim before it takes a C#### number, and puts the pending file back.
- `check_cited_pmids.py` (network) checks that every `cited_pmids` entry resolves in PubMed, in the `cited-pmids.yml` workflow on pull requests that touch `claims/`.
  It makes no request when no claim cites a PMID.
  Exit 0 ok, 1 an entry does not resolve, 2 could not run.

```bash
uv run python scientific-governance/claim-validation-harness/check_cited_pmids.py [--claims-dir DIR]
```

### Claim structure (claim_contract v3.0, DESIGN.md Part A)

- **History.** `curation_history` (extracted, grounded, verified, accepted, rejected, resurrected; each entry has the date we acted and the agent) replaces `extracted_by`, `verified_by`, `curated_by` and their dates. `literature_history` (reinforced_by, contradicted_by) holds a PMID and the paper's date. `status` must equal the state the latest curation event leads to (`curation_history.status_after` in the contract); `refuted` is no longer a status. Dates must be real and not go backwards, the first event is `extracted`, an `accepted` event is by rey or human, a `rejected` event carries the claim's `rejection_class`, and a `resurrected` event carries a reason.
- **Dates and identifiers.** `source_date` (the paper's publication date) is required. Sources are `PMID:12345678` and `DOI:10.xxxx/yyyy`, also in `cited_pmids` and `supporting_dois`.
- **Evidence type.** `evidence_type` is one of eight ECO terms (`evidence_types` in the contract holds the exact labels). A secondary claim must have `ECO:0000033`, and `ECO:0000033` is only allowed on a secondary claim; the strength cap of 2 and "a secondary claim cannot be accepted" stay. The strength rubric is guidance reported as a WARN (`enforcement` in `evidence_rubric.yaml`).
- **Provenance.** `agent_type` is stored and must follow `curation_history` (text_mining_agent; manual_validation_of_automated_agent once a human verified or accepted it; manual_agent if a person extracted it). `knowledge_level` (Dirk sets it from the wording; no default) is required on every claim.
- **Context.** `organism`, `cell_line`, `cell_type`, `tissue`, `genotype`, `construct`, `assay` hold the paper's words; each has an identifier field where one exists, and an identifier needs its text. `organism` is not `in_vitro`. `variant` is an object (text and reference sequence as written, then Otto's normalized forms with tool, version and date).
- **No triple.** A claim may have `semantic_triple` null. After a `grounded` event it then needs non-empty `related_nodes`. There is no `graph_representation` field.

### Domain/range check (claim_contract v2.5, issue #138)

For accepted and pending claims (rejected exempt) with a non-null `semantic_triple`, the type of the subject and of the object must be in the predicate's `from` and `to` lists in `edge_constraints.yaml`.
The type of a CURIE is the `label` of the `related_nodes` entry whose `identifier` equals it (never a CURIE prefix); a node with several labels passes if any is allowed.
A CURIE with no matching `related_nodes` entry is a FAIL (`missing_related_node`); a type outside `from`/`to` is reported as WARN or FAIL according to `domain_range_check.enforcement` in `claim_contract.yaml` (currently `WARN`).
A contract without the `domain_range_check` block is a `SpecError` (exit 2).

## Recent governance upgrades

- **CURIE prefix allowlists (`node_schemas.yaml` v2.1, PRs #548 & #617):** Each entity label with a defined identifier scheme declares `allowed_id_prefixes` in Biolink / RTX-KG2 / Monarch canonical priority order, enforced case-sensitively by `claim_validator.py` on every claim's `related_nodes` (including model-organism phenotypes: `MP:`, `ZP:`, `FBcv:`, `WBPhenotype:`, `APO:`, and `FYPO:` alongside `HP:`, `UPHENO:`, `EFO:`, and `NCIT:`).
- **Sequential claim IDs (`claims/schema.json`, PR #484):** Permanent IDs accept 4 or more digits (`^[CR][0-9]{4,}$`, zero-padded to at least 4: `C0001`–`C9999`, `C10000+`, and `R0001`–`R9999`, `R10000+`), with `resurrected_from` matching `^R[0-9]{4,}$`.
- **Historical `source_year` (`claims/schema.json`, PR #547):** `source_year` minimum lowered to `>= 1880` so foundational NF1 literature from von Recklinghausen (1882) onward validates cleanly.
- **Assertion deterministic spine (`assertion_contract.yaml` v1.0, `assertions/schema.json`, `assertion_validator.py`, `scripts/reserve_assertion_id.py`, issue #5650 / PR #9414):** Adds the human-owned contract, Draft-07 schema, pre-commit/CI validator (enforcing accepted-claim provenance at `corpus_commit`, PMID anti-fabrication, verdict/independent-study counting rules, forbidden `confidence_score`, mandatory primary `search` + distinct adversarial `counter_search`, and verdict-matched subfolder placement under `assertions/accepted/<verdict>/A####.json`), and atomic software-assigned IDs (`pending_<8hex>`, `A####`, `AR####`) with `curation_history` (`proposed`, `returned`, `revised`, `accepted`, `rejected`, `superseded`). Accepted `verdict: insufficient` gaps live in `assertions/accepted/insufficient/` so verified NF1 knowledge gaps are separated cleanly by verdict.
