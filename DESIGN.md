# Design — nf1-swarm

## Overview

nf1-swarm compiles the known history of NF1 biology and clinical outcomes into a knowledge graph.
Our edge over existing biomedical graphs is that history is the point: every statement is tied to the paper that made it and to a date, so the graph can say what was known, when.

This document is a **record of our thinking, not ground truth.**
We are improving it as we decide.
Whatever is settled here becomes the design used to fill out the rest of the graph, and when a decision replaces a section, the section is rewritten.
Each item below is marked:

- **Decided**: Gregory has agreed.
- **Proposed**: a recommendation that has not been agreed.
- **Open**: not decided, with the options as we understand them.

## Two layers: claims and graph

Two different things happen here, and we design them separately.

| | Claim | Graph |
|---|---|---|
| What it is | One finding from one paper, as a validated JSON file in `claims/` | Neo4j database of entities and the relationships between them |
| Job | Hold everything needed to check the finding: verbatim quote, evidence type, context, who handled it, when | Make accepted knowledge traversable and fast to query |
| Shape | Expressive: free text, quotes, findings that do not fit a triple | Strict: every edge joins grounded, typed entities |
| Written by | Dirk extracts; Otto grounds; Archie verifies; Stan scores; Rey curates | Kim, only from accepted claims |
| Governed by | `claims/schema.json`, `claim_contract.yaml`, the validator | `node_schemas.yaml`, `edge_constraints.yaml`, numbered migrations |
| State of design | **Largely decided** (Part A) | **Not yet decided** (Part B) |

A claim moves Dirk → Otto → Rey → Kim, with Archie and Stan joining when a claim needs them.
The claim file accumulates the record at each stop; the graph receives what Rey has accepted.
The claim design has to let the graph populate, but the two are designed on their own terms.

---

# Part A — Claims

## A1. What a claim is — Decided

A claim is one falsifiable statement taken from one paper, stored as a JSON file in `claims/pending/`, `claims/accepted/` or `claims/rejected/` according to its status.
It is the source record.
Required fields: `claim_text`, `claim_type`, `evidence_strength`, `evidence_type`, `extracted_by`, `extraction_date`, `status` (`claims/schema.json`).

Fields by purpose:

| Purpose | Fields |
|---|---|
| The statement | `claim_text`, `claim_type`, `source_quote` (verbatim, from the paper), `bel_notation` |
| The source | `source_pmid`, `source_doi`, `source_title`, `source_year`, `source_date`, `source_tier` (primary or secondary), `cited_pmids`, `supporting_dois` |
| The grounding | `semantic_triple`, `related_nodes`, `graph_representation` (`direct_edge` or `claim_only`) |
| Context | `organism`, `cell_type`, `cell_type_id`, `tissue`, `tissue_id` |
| Evidence | `evidence_type`, `evidence_strength` (1–5, `evidence_rubric.yaml`), `confidence_score` (Stan), `independence_flags` |
| Handling | `extracted_by` / `extraction_date`, `verified_by` / `verification_date`, `curated_by` / `curation_date`, `status`, `rejection_reason`, `rejection_class`, `resurrected_from` |

## A2. The predicate says what the paper found; strength is a property — Decided

The predicate of a claim's triple states the finding.
How well supported the finding is lives in `evidence_strength`, `evidence_type` and `confidence_score`.
No predicate is chosen by strength.
A phase 2 trial that reports a response is `TREATS` at strength 3, not a separate "in trials" predicate.
(An earlier rule split `TREATS` from `IN_CLINICAL_TRIALS_FOR` by strength; it affected two accepted claims in all of NF1 and was removed in #182.)
Anyone who wants only strong evidence filters on strength.

This matches the graphs we compared: Biolink and RTX-KG2 keep what a source says apart from how well supported it is.

## A3. Every claim is dated by its paper — Decided

Each claim carries the date its source was published (`source_date`, with `source_year` for coarse filtering).
This is the claim's primary clock: it answers "what was known by year X".
As of 2026-12-06 `source_date` is set on 1 of 29 accepted claims; the rest carry `source_year` only and need a backfill from PubMed.

## A4. Claim lifecycle — Decided vocabulary, details open

A claim passes through these states, each with a date and an agent:

`extracted` → `grounded` → `verified` → `accepted` | `rejected` | `refuted` → `resurrected`

`curation_date`, `verification_date` and `extraction_date` already record most of these on the claim file.
Whether the full history is kept as a list of events on the claim file, or reconstructed, is part of the graph question (B6).

**Proposed addition: `reinforced_by`.**
A later paper that supports an earlier claim.
Two ways to model it: an explicit event pointing at the later paper, or derived, because a second paper asserting the same triple is already another claim on the same edge.
Explicit is clearer; derived is cheaper.
Open.
The same question applies to `refuted`.

### Rejection classification — carried over

`rejection_class` is set when `status` is `rejected` or `refuted`:

| rejection_class | Meaning | Next action |
|----------------|---------|-------------|
| `structural` | Encoding problem (bad CURIE, wrong predicate, needs splitting) | Route back to Otto for re-grounding |
| `biological` | Biology is wrong, unsupported, or out of scope | Written to the graph as `refuted`; terminal |

## A5. Context lives on the claim — Decided in principle, fields open

A claim records the context in which it was demonstrated: organism, cell type, tissue.
Context is expressed as qualifiers on the claim, **not as new node types**.
Yeast and mutant constructs (#163) are therefore claims about the human entities, with organism and construct as context.

Open:
- Which fields.
  `organism` (one value from a fixed list), `cell_type` and `tissue` exist.
  There is no field for a construct or mutant.
  As of 2026-12-06 `organism` is set on 1 of 29 accepted and 47 of 161 pending claims; `cell_type` and `tissue` on none.
- One context per claim, or several.
  C0032 says "yeast RAS2 and human H-ras" in one claim, which would be split in two under a one-context rule.

## A6. Provenance fields and standard identifiers — Decided to adopt; values open

Claims carry `knowledge_level` and `agent_type`, using the Biolink value lists, plus standard identifiers wherever the other knowledge bases already use them.

- `knowledge_level` (Biolink): `knowledge_assertion`, `logical_entailment`, `prediction`, `statistical_association`, `text_co_occurrence`, `observation`, `not_provided`.
  It depends on what the claim says: "34 of 50 had a partial response" is an `observation`; "selumetinib treats plexiform neurofibroma" is an assertion.
- `agent_type` (Biolink): `manual_agent`, `automated_agent`, `data_analysis_pipeline`, `computational_model`, `text_mining_agent`, `image_processing_agent`, `manual_validation_of_automated_agent`, `not_provided`.

Proposed defaults, to be settled by Rey: `text_mining_agent` for a claim extracted from a paper by an agent; `manual_validation_of_automated_agent` once a human has verified or curated it; `manual_agent` for a claim a person wrote.
(`computational_model` is Biolink's term for rule- or ML-based prediction, which is not what extraction is.)
Open: the default `knowledge_level` per `evidence_type`, and which standard identifiers to use for evidence types and sources (Evidence and Conclusion Ontology and infores identifiers are candidates; how Monarch and DisMech handle literature-derived claims has not been checked).

## A7. Claim-only claims — Existing design, under review

A claim with `graph_representation: claim_only` has a null `semantic_triple` and lists its entities in `related_nodes`. 9 of 29 accepted and about 156 of 161 pending claims have no triple today.
Whether this stays a permanent category for findings no predicate fits (the SPRINT outcome measures) or a holding state is open.

## A8. Current claim counts

As of 2026-12-06: 224 claim files (29 accepted, 161 pending, 34 rejected).
All pass the validator.

---

# Part B — The Graph

Nothing in Part B has been settled except where marked.
The sections below describe what exists, then the questions that remain.

## B1. Database — Decided

Neo4j Community 5.x, `bolt://localhost:7687`, Cypher.
The property graph model maps cleanly to biological entities and relationships, and the Neo4j MCP server makes it agent-queryable.
Only Kim writes to the live graph.

Constraints (carried over): every schema change is a numbered migration in `knowledge_graph/migrations/`; no new node label or edge type without a GitHub issue and Rey's approval.

## B2. What exists today — under review

This is the current implementation, listed so we can see what we are deciding about.

**13 node labels** (`node_schemas.yaml`): `Gene`, `Protein`, `Pathway`, `Mutation`, `Phenotype`, `Disease`, `Drug`, `ClinicalTrial`, `Publication`, `Claim`, `CellLine`, `AnimalModel`, `Dataset`.

**19 edge types** (`edge_constraints.yaml`): the biological predicates `ENCODES`, `ACTIVATES`, `INHIBITS`, `TREATS`, `BENEFICIAL_IN_MODELS_OF`, `TARGETS`, `CAUSES`, `GENE_ASSOCIATED_WITH_CONDITION`, `HAS_PHENOTYPE`, `PART_OF`, `HOMOLOGOUS_TO`, `FOUND_IN`, `HAS_ADVERSE_EVENT`, each mapped to a Biolink predicate, and the claim structure edges `HAS_SUBJECT`, `HAS_OBJECT`, `EXTRACTED_FROM`, `SUPPORTS`, `CONTRADICTS`, `VALIDATED_IN`.

**Two layers of representation.**
An accepted claim with a triple becomes a `Claim` node with `HAS_SUBJECT` and `HAS_OBJECT` edges to its entities, plus one coalesced typed edge between the entities (for example `Drug -[:TREATS]-> Disease`).
The coalesced edge is keyed on subject, predicate, object and `result_polarity`, and lists the supporting `claim_ids`.
This is the RTX-KG2 pattern.
A claim-only claim gets only the `Claim` node and `HAS_OBJECT` edges.
The `ABOUT` edge is retired.

**Seeds.**
`knowledge_graph/seeds/` creates about 41 nodes and 17 relationships with no claim behind them: ontology scaffolding plus the two FDA approvals (selumetinib 2020-04-10, mirdametinib 2025-02-11), which were decided in #157 to stay as seed facts.

**Context.**
Context fields exist on the claim file but are not copied to the `Claim` node or the edge.

## B3. Epistemic states — Proposed (earlier thinking)

A missing edge is ambiguous: untested, tested with no effect, refuted, or a paper we have not processed.
Treating all four as "no edge" destroys information.
We distinguish:

| State | Representation | When |
|---|---|---|
| **Asserted** | `Claim` node with `status: accepted`, entity links, coalesced direct edge | Rey accepts |
| **Refuted** | `Claim` node with `status: refuted`, `CONTRADICTS` to any conflicting accepted claim | Rey rejects as `biological`, or Archie returns CONTRADICTED |
| **Untested** | No claim. If RTX-KG2 also has no edge, genuinely untested; if it has one we have not processed, a pipeline gap | — |

Biological rejections stay in the graph as refuted claims: they record what has been ruled out and what not to re-derive.
Gap-map queries (every gene–disease pair: asserted, refuted, or silent) are a later use.

## B4. What the graph is for

The published biomedical graphs are used mainly to generate hypotheses and answer questions with evidence behind each answer.
Demonstrated uses include drug repurposing (Hetionet's Rephetio scored 209,168 drug–disease pairs from path types; a literature-extended graph helped identify baricitinib for COVID-19), rare disease gene and drug prioritisation, and question answering over evidence-qualified edges (Translator).
Two query shapes recur: a pattern query for drugs touching two hypothesised mechanisms, and path counts between a drug and a disease.
Almost all existing graphs describe a current snapshot.
What we add is history, which also allows a retrospective test: what would the graph have suggested before a later result?

What the graph must support, as a working list: path queries over typed edges, evidence-qualified answers (every answer shows its claims and quotes), and "as of" queries (B6).

## B5. Open graph questions

**G1. Primary object.**
Is the edge between entities the main thing, with claims as provenance, or is the claim primary with edges derived?
The current design is both: a claim node and a coalesced edge.
Statement-centric graphs (Biolink associations, nanopublications, Wikidata statements) keep the evidence on the statement.

**G2. How claims combine into edges, and context in the graph.**
Does the `Claim` node copy the context from the claim file?
Does context affect which claims share an edge?
Today two claims with the same subject, predicate, object and polarity share an edge regardless of organism.
Context is carried by the claim (A5), and the edge is a summary, so a query for human-only evidence filters claims.

**G3. Seeds and node identity.**
Seed nodes are keyed by name; claims use CURIEs.
A claim attaches to a seed node only if both resolve to the same node, and the two writer paths key nodes differently (#157).
The expectation is that seeds are largely overwritten by claim-backed content once the structure is settled; #179 tracks it.
The approval facts stay as seed facts.

**G4. Claim-only representation.**
How findings with no triple (A7) are made queryable, for example outcome measures, without new node types.

**G5. Refutation and reinforcement.**
How `refuted` and `reinforced_by` (A4) appear in the graph: an edge between claims, a property, or a lifecycle event.

**G6. Provenance on edges.**
Biolink requires `knowledge_level`, `agent_type` and a primary knowledge source on every edge.
We adopt the first two on claims (A6).
Open: whether the edge carries them, and how an edge that merges an observation and an assertion records both.

**G7. Further Biolink alignment.**
Qualified predicates (predicate plus aspect and direction instead of a new predicate per case), the original wording of the source predicate, deprecation and replacement of nodes when terms merge or genes are renamed, and the schema version stored in the graph (RTX-KG2 does this).

**G8. Graph versus lookup database.**
Neo4j holds claims and entities; a SQLite lookup holds papers only.
The line between them is implicit (#174).

**G9. Can the graph be rebuilt from the claim files?**
If re-running the migrations reproduces the graph, the claim files are the single source of truth and the graph is a derived view.
This has not been verified.

## B6. Time — Open, with one piece decided

**Decided (A3):** every claim is dated by its paper.

**Open: how do we answer "what did we have accepted on date D?"**
The paper date says what was known by year X.
It does not say when we accepted, refuted or resurrected a claim.
Three candidates:

1. **`ClaimEvent` nodes.**
   A small record per state change, attached to the claim, with `event_type`, `date`, `agent`, an optional `reason` and the `pmid` that triggered it:
   ```
   (c:Claim)-[:HAD_EVENT]->(e:ClaimEvent {event_type, date, agent, reason, pmid})
   ```
   `event_type` takes the lifecycle vocabulary of A4.
   Example: `extracted 2026-11-17 dirk` → `grounded` → `accepted 2026-11-18 rey` → `refuted 2027-03-15 archie (contradicted by PMID:38291847)` → `resurrected 2028-01-10 rey (new evidence PMID:40112934)`.
   The Claim node holds current state; the chain holds history.
   This was an earlier proposal in this file and is not built.
2. **Dated edge versions (THBKG).**
   The temporal graph THBKG (arXiv 2608.05982, a preprint) puts a year on every evidence edge and writes a new edge only in years when the evidence changes, so the history is lossless; the value at year *y* is the latest edge before *y*.
   The "as of" query is a filter on edge date.
   Definitional edges (subtype, part-of) carry a sentinel date and are never filtered out; evidence edges without a resolvable dated source are not admitted.
   It has no event nodes and no notion of refutation.
   Its caveat applies to us: an edge is dated when the evidence entered the record, which is not always when the science was done.
3. **Release snapshots.**
   Tag the graph at each release so "what did the graph hold at D" is answered by the snapshot.
   THBKG does this per Open Targets release; RTX-KG2 versions its builds (the major version increments on a schema change).

These are not exclusive.
What each costs against a claim that is accepted, refuted and then resurrected has not been worked out.

Also open under this heading:
- **Edge dates.**
  Our edge has no date.
  At least a derived `first_reported` is needed.
- **Edge properties that hold today's value** (`opposing_claim_count`, confidence) cannot answer an "as of" question, because the value was computed today.
  They need to be derived from claims as of a date, or versioned.
- **Which clock an "as of" query uses by default**: the paper date, the acceptance date, or a choice per query. #169 prototypes a slice dated by approval date.
- **Definitional versus evidential edges.**
  Timeless edges versus edges that need a dated claim (relevant to G3).

## B7. Reference graphs

What we compared, and what each is useful for:

| Graph | Useful for | Source |
|---|---|---|
| RTX-KG2 | Edge fields: `predicate`, `source_predicate`, `negated`, `primary_knowledge_source`, `publications`, qualified predicates; node `deprecated` and `replaced_by`; build versioning | github.com/RTXteam/RTX-KG2 (README "Schema of the JSON KG2", `docs/biolink-kg-schema.md`) |
| Biolink Model / Monarch | `Association` with evidence, `knowledge_level`, `agent_type`, `primary_knowledge_source`, `negated`, qualifiers, context | biolink.github.io/biolink-model |
| DisMech (Monarch) | Closest analogue: AI-curated from the literature under human review; every claim has a PMID, an exact quote validated against the source, and ontology-bound entities | dismech.monarchinitiative.org |
| THBKG | Time on the edge, as-of queries, definitional edges | arxiv.org/html/2608.05982v1 |
| Hetionet / Rephetio, SPOKE, PrimeKG | Typed-edge graphs built from databases; path-based drug repurposing | elifesciences.org/articles/26726; PMC9940622; PMC9893183 |
| Nanopublications, Wikidata | Statement with provenance and qualifiers | nanopub.net |

We found no existing NF1 knowledge graph in a limited search; the NF Data Portal is a repository, not a graph.

---

# Governance and testing

## Tests as data (Vaccari, 2026)

When agents write both production code and test code, the tests lose their protective value.
The contract is moved into data, not code.

- **`scientific-governance/scientific-claim-rules/`**: trusted, human-written YAML specs.
  Only Rey or Gregory may modify.
- **`scientific-governance/required-graph-assertions/`**: test data.
  Agents add rows to CSV/YAML tables.
- **`scientific-governance/claim-validation-harness/`**: protected.
  The validator and its tests.
  Changes need a PR.
- **`scientific-governance/approved-graph-snapshots/`**: approval snapshots.
  Require explicit human approval to change.

## Specification-first verification (AlphaProof Code, DeepMind, 2026)

Humans write the specification of correctness.
Agents write claims that must comply.
Claims failing the validator are rejected regardless of who wrote them.
The specifications:
- `scientific-governance/scientific-claim-rules/claim_contract.yaml`
- `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`
- `scientific-governance/scientific-claim-rules/edge_constraints.yaml`
- `scientific-governance/scientific-claim-rules/node_schemas.yaml`

## Guard rails

- Changes to `scientific-governance/` and `claims/schema.json` need a PR; the pre-push hook refuses a direct push to `main`.
- CI (`ci.yml`) runs `claim_validator.py` and `approval_checker.py` on every push to `main` and on manual dispatch; `daily-health.yml` re-runs them daily.
  There is no pull-request-time validation gate (the only PR-triggered workflow is the Discord notification), so run `scientific-governance/claim-validation-harness/run_tests.sh` locally before opening a PR.
- Agents write test DATA (new CSV rows, new YAML blocks), never harness code.

## Schema versioning

All Neo4j schema changes are numbered Cypher migration files in `knowledge_graph/migrations/`.
Migrations are idempotent (MERGE / IF NOT EXISTS) and run in order by `bootstrap.py`.
An applied migration is never edited; a change is a new migration.
