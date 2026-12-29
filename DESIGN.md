# Design — nf1-swarm

## Overview

nf1-swarm compiles the known history of NF1 biology and clinical outcomes into a knowledge graph.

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
| What it is | One finding from one paper, as a validated JSON file in `claims/` | Derived property graph of entities and relationships (embedded LadybugDB, `knowledge-graph/nf1_kg.lbug`) |
| Job | Hold everything needed to check the finding: verbatim quote, evidence type, context, who handled it, when | Make accepted knowledge traversable and fast to query |
| Shape | Expressive: free text, quotes, findings that do not fit a triple | Strict: every edge joins grounded, typed entities |
| Written by | Dirk extracts; Otto grounds; Archie verifies; Rey curates | Kim, only from accepted claims |
| Governed by | `claims/schema.json`, `claim_contract.yaml`, the validator | `node_schemas.yaml`, `edge_constraints.yaml`, `scripts/build_ladybug.py` (migrations 001–013 frozen) |
| State of design | **Decided** (Part A) | **Decided** (Part B: G1–G6, G9, B6; builder implemented 2026-12-11; G7–G8 open) |

A claim moves Dirk → Otto → Rey → Kim, with Archie verifying when needed. Separately, Stan answers scientific questions from accepted claims as Assertions, each with a scope and a verdict; Agnes judges and accepts them into `assertions/accepted/<verdict>/A####.json` (governed by `assertions/schema.json` and `assertion_contract.yaml`, compiled into LadybugDB via `scripts/assertion_graph.py`).
The claim file accumulates the record at each stop; the graph receives what Rey has accepted.
The claim design has to let the graph populate, but the two are designed on their own terms.

---

# Part A — Claims

## A1. What a claim is — Decided

A claim is one falsifiable statement taken from one paper, stored as a JSON file in `claims/pending/`, `claims/secondary/` (review-sourced secondary leads, excluded from graph and README stats), `claims/accepted/` or `claims/rejected/` according to its tier and status.
It is the source record.
Required fields: `claim_text`, `claim_type`, `evidence_strength`, `evidence_type`, `status`, `curation_history`, `source_date`, `agent_type` (`claims/schema.json`).

Fields by purpose:

| Purpose | Fields |
|---|---|
| The statement | `claim_text`, `claim_type`, `source_quote` (verbatim, from the paper), `bel_notation` |
| The source | `source_pmid`, `source_doi`, `source_title`, `source_year`, `source_date`, `source_tier` (primary or secondary), `cited_pmids`, `supporting_dois` |
| The grounding | `semantic_triple` (optional), `related_nodes` |
| Context | `organism`, `cell_line`, `cell_type`, `tissue`, `genotype`, `construct`, `assay` as text, with `organism_id`, `cell_line_id`, `cell_type_id`, `tissue_id`, `genotype_id`, `assay_id`, and a `variant` object (A5) |
| Evidence | `evidence_type` (ECO, A6), `evidence_strength` (1–5, `evidence_rubric.yaml`), `knowledge_level`, `agent_type`, `confidence_score` (reserved, not assigned during review), `independence_flags` |
| Handling | `curation_history`, `literature_history` (A4), `status`, `resurrected_from` |

## A2. The predicate says what the paper found; strength is a property — Decided

The predicate of a claim's triple states the finding.
Evidence annotations include `evidence_strength` and `evidence_type`. Evidence synthesis does not populate `confidence_score`.
No predicate is chosen by strength.
Anyone who wants only strong evidence filters on strength.

This matches the graphs we compared: Biolink and RTX-KG2 keep what a source says apart from how well supported it is.

## A3. Every claim is dated by its paper — Decided

Each claim carries the date its source was published (`source_date`, with `source_year` for coarse filtering).
This is the claim's primary clock: it answers "what was known by year X".
`source_date` is set on every claim, from PubMed; the online date is used when the print date has no day, and `source_year` is the year of that date.

## A4. Claim history — Decided

A claim keeps its own history, in two separate sections of the claim JSON.
The two are never mixed, because they record different things, on different clocks, by different actors.

| | `curation_history` (our process) | `literature_history` (what the science did) |
|---|---|---|
| Question it answers | What did we do with this claim? | What did later papers do to it? |
| Who acts | Our agents and the human PI | Authors of later papers |
| Clock | The date we acted | The date the paper was published |
| Vocabulary | `extracted`, `grounded`, `verified`, `accepted`, `rejected`, `resurrected` | `reinforced_by`, `contradicted_by` |
| Entry fields | event, date, agent, optional reason; for `rejected`, the `rejection_class` | event, PMID, the paper's date |

The vocabularies are closed: no other terms are used, so that two terms never mean the same thing.
`grounded` and `verified` may appear more than once, for example when a structurally rejected claim is re-grounded.
`resurrected` is our act of reopening a rejected claim on new evidence, so it belongs to curation, and the new paper is cited in its reason.
`status` is the current state, taken from the latest curation event.

**`refuted` is no longer a curation term.**
When we judge a claim biologically wrong, the event is `rejected` with `rejection_class: biological`.
When a later paper contradicts a claim, the literature event is `contradicted_by`.
The two can disagree: a claim we accepted can be contradicted by a later paper, and its status stays `accepted` while its literature history records the contradiction.

**Literature entries are edits to the existing claim.**
When a later paper reinforces or contradicts a claim, one entry is appended to that claim's `literature_history`.
The entry carries the PMID and the paper's date, and nothing else.
It does not point at another claim; if we have extracted a claim from that paper, its `source_pmid` is the join.
`retracted` is not used.

**Who appends a literature entry — Decided.**
Dirk appends it, because he is the one reading the later paper and has its PMID and date.
He adds the entry to the older claim while he extracts the new one, and Rey confirms it when she curates the new claim.
The validator has no rule against editing an accepted claim and checks each file on its own, so the edit passes like any other; git records every change, and no further check is added.
He finds the older claim through the existing triple index; how well that works for claims without a triple has not been checked.
The schema, contract and validator implement this section (PR #187, issue #186).
`curation_history` replaces the old `extracted_by`, `verified_by`, `curated_by` and date fields; the backfill rebuilt it for every existing claim from those fields (`scripts/backfill/`).

### Rejection classification — carried over

`rejection_class` is set on a `rejected` event:

| rejection_class | Meaning | Next action |
|----------------|---------|-------------|
| `structural` | Encoding problem (bad CURIE, wrong predicate, needs splitting) | Route back to Otto for re-grounding |
| `biological` | Biology is wrong, unsupported, or out of scope | Kept as a rejected claim; how the graph shows it is G5; terminal |

## A5. Context lives on the claim — Decided

A claim records the context in which it was demonstrated.
Context is expressed as fields on the claim, **not as new node types**.
Yeast and mutant constructs (#163) are therefore claims about the human entities, with organism, variant and construct as context.

Each field holds the text as the paper gives it, and a standard identifier where one exists.
Dirk records the text verbatim at extraction, Otto grounds it to the identifier, and Archie checks the identifier against the paper at verification.

| Field | Text | Standard identifier |
|---|---|---|
| Organism | `organism` | NCBI Taxonomy (`organism_id`) |
| Cell line | `cell_line` | Cellosaurus accession (`cell_line_id`, `CVCL_…`) |
| Cell type | `cell_type` | Cell Ontology (`cell_type_id`) |
| Tissue | `tissue` | UBERON (`tissue_id`) |
| Variant | as written in the paper | HGVS, normalized by Otto (see below) |
| Genotype (animal models) | `genotype`, as written | MGI allele accession (`genotype_id`) |
| Construct | `construct`, as written | none |
| Assay | `assay`, as written | optional OBI identifier (`assay_id`) |

`in_vitro` leaves the organism list: it describes the system, not an organism, and `evidence_type` says whether an assay used living cells or was cell-free (A6).
A cell line is its own field, since it is a specific reagent and not a type of cell.
**Variants — Decided.**
The variant carries HGVS only; a ClinGen Allele Registry identifier is not required.
A bare `c.` position is ambiguous, so Otto normalizes every variant at grounding, and Rey spot-checks 3 to 5 normalizations against NCBI Variation Viewer or Mutalyzer when the first variant-bearing claims arrive.
The claim records:

1. the variant text exactly as the paper wrote it;
2. the reference sequence as the paper wrote it, with its version, or "not stated" (never filled in);
3. genomic HGVS on `NC_000017.11` (GRCh38), taken from a validator, with the tool, its version and the date;
4. the MANE Select equivalent: `NM_001042492.3` for the `c.` form and `NP_001035957.1` for the `p.` form.

The reason is that MANE Select differs from the older `NM_000267` transcripts by a 63-nucleotide insertion after `c.4110`.
Positions up to `c.4110` are identical, and from `c.4111` the `c.` numbers shift by 63 and the `p.` numbers by 21, so the same `c.` number is a different base on the two transcripts.
`NM_000267.3` and `NM_000267.4` have identical coding sequences and numbering.
The node key for a mutation in the graph is a graph question (Part B).

**Identifiers confirmed by Otto on 2026-12-06:**
organism, NCBI Taxonomy (`NCBITaxon:9606` human, `10090` mouse, `4932` yeast species or `559292` for strain S288C; grounding accepts both species and strain);
cell line, Cellosaurus (`CVCL_8916` is ST88-14);
cell type, Cell Ontology (`CL:0002573` is Schwann cell);
tissue, UBERON (`UBERON:0001021` is nerve);
genotype, MGI allele accessions with zygosity and the Cre driver, treating the genotype string as text.
Construct stays free text, and assay is free text with an optional OBI identifier.
Cell Ontology has no neurofibroma or MPNST cell types and UBERON has no peripheral nerve or tumor terms, so tumor identity belongs to MONDO; xenografts and primary cultures have no Cellosaurus entry and use cell type, tissue and text.

Dirk's and Otto's skills, the schema and the validator implement this section (PR #187).

Still open: whether construct and assay have a usable vocabulary.

**One context per claim.**
Each field holds a single value.
A sentence in a paper that covers two contexts, such as C0032 ("yeast RAS2 and human H-ras"), is split into two claims that share the verbatim quote.
Splitting is existing practice (`structural` rejection covers "needs splitting").
A finding that is itself a comparison between contexts is rare, and is handled by hand when it appears.

## A6. Provenance fields and standard identifiers — Decided

Claims carry `knowledge_level` and `agent_type`, using Biolink value lists, restricted to the values we use.
Both are stored on the claim.

**`knowledge_level`: Dirk sets it per claim from the wording of the claim.**
There is no default by `evidence_type`: the same `evidence_type` spans several levels (a `cohort_study` claim can be an observation, a statistical association or an assertion).
Rey checks it at curation.
The allowed values are:

| Value | Use it when the claim |
|---|---|
| `observation` | reports what was measured or observed in a specific study, for example "28 of 50 patients had a partial response" |
| `statistical_association` | reports an association or correlation between variables in a cohort |
| `knowledge_assertion` | states a conclusion, consensus or fact, for example "SPRED1 variants cause Legius syndrome" |
| `prediction` | reports a computational or inferred result |
| `not_provided` | cannot be determined |

`text_co_occurrence` and `logical_entailment` are not used: we extract a paper's own statement, not a co-mention count or a derived conclusion.

**`agent_type` rule.**
Every claim is `text_mining_agent`: Dirk extracts it from a paper, and Rey and Archie are agents too, so their work does not change it.
It becomes `manual_validation_of_automated_agent` only when a `human` verified or accepted event appears in `curation_history`, and the stored value is then updated.
It is `manual_agent` if a person wrote the claim.
(`computational_model` is Biolink's term for rule- or ML-based prediction, which is not what extraction is.)
As of 2026-12-06 no claim records a human: all 224 were extracted by Dirk, all 29 accepted were curated by Rey, and none has a `verified_by`.

**Evidence type: a closed list of ECO terms — Decided (C6).**
`evidence_type` uses terms from the Evidence and Conclusion Ontology (ECO), the community standard for types of evidence, which Biolink also uses.
It replaces our nine invented words (`biochemical_proof`, `rct`, `cohort_study`, `case_report`, `computational`, `preclinical_in_vivo`, `preclinical_in_vitro`, `systematic_review`, `expert_opinion`).
To keep the vocabulary closed, we adopt a short fixed list of eight ECO terms, not the full ontology of over 1,500.
Otto chooses the terms and Rey approves them.
The strength rubric's allowed evidence types are rewritten in those terms, and existing claims are converted at the backfill.
There is no separate study-design field: ECO's coarser list is accepted, so `rct` and `cohort_study` become one term.
The list, proposed by Otto and approved by Rey after she corrected two weak fits, is:

| Our word | ECO term |
|---|---|
| `rct`, `cohort_study`, `case_report` | `ECO:0000180` clinical study evidence |
| `preclinical_in_vivo` | `ECO:0000179` animal model system study evidence |
| `preclinical_in_vitro` | `ECO:0000178` in vivo assay evidence for cultured cells and yeast, or `ECO:0000181` in vitro assay evidence for cell-free components |
| `biochemical_proof` | `ECO:0000181` in vitro assay evidence |
| `computational` | `ECO:0007672` computational evidence, plus `ECO:0000044` sequence similarity evidence for homology claims |
| `expert_opinion` | `ECO:0000034` author statement without traceable support, or `ECO:0000033` author statement supported by traceable reference for a secondary claim |
| `systematic_review` | dropped: a review is a secondary source, so a finding taken from one is a secondary claim with `ECO:0000033` |

ECO's "in vivo assay evidence" (`ECO:0000178`) means cultured cells or living tissue grown in a medium, not an animal study.
Dirk chooses between `ECO:0000178` and `ECO:0000181` from the methods section: living cells, including cultured cells and yeast, are `ECO:0000178`, and cell-free assays on purified components are `ECO:0000181`.

**Rubric rewrite — Decided by Rey.**
- The strength rubric and the per-claim-type lists in the contract are rewritten in ECO terms.
- `ECO:0000181` is allowed at strength 4.
- Strength 5 depends on independent replication (two or more independent studies showing the same result), not on evidence type.
- The lines that separated `rct` from `cohort_study` are dropped; `ECO:0000180` is allowed at strengths 2 to 5, and the curator assigns strength from study quality.
- `secondary_evidence_type_override` is removed; `ECO:0000033` is added to the allowed list of all seven claim types, and the validator checks both directions: a secondary claim must have `ECO:0000033`, and `ECO:0000033` must be on a secondary claim. The existing strength cap of 2 and the rule that a secondary claim cannot be accepted stay.
- The rewritten rubric is guidance, enforced as a WARN, and promoted to a FAIL once a curator review of the accepted claims confirms their strength and type pairings.
- All of this lands in one governance PR with the schema and contract changes.

**Sources: Decided.**
The paper is recorded as `source_pmid` and `source_doi`, written as identifiers such as `PMID:12345678`.
The `infores` identifier that Biolink uses for `primary_knowledge_source` names a resource, which for us is nf1-swarm itself.
That is an export question and belongs with the graph (G6), not the claim.

## A7. Claims without a triple — Decided

A claim may have no `semantic_triple`.
Its entities are listed in `related_nodes`, which must then be non-empty.
There is no `graph_representation` field: the claim holds no instruction about how it enters the graph.
A claim with a null triple has no triple by design once it has a `grounded` event in `curation_history` or is accepted; before that it has simply not been grounded yet.
Existing accepted claims carry no `grounded` event, because no date for one was recorded and none was invented.
How such a claim is written to the graph is decided separately, outside the claim structure (G4).

As of 2026-12-06, 9 of 29 accepted claims have no triple: seven selumetinib phase 2 outcome measures (C0011, C0013 to C0018), the yeast complementation experiment C0031 and the Legius diagnostic criteria C0036.
156 of 161 pending claims have no triple yet because they have not been grounded.
The `graph_representation` field and the contract rule that ties it to the triple are removed from the schema, contract, validator and Kim's skill (PR #187).

## A8. Baseline claim counts (Part A backfill, 2026-12-07)

For live, auto-updated claim and graph counts, see `README.md`.
As of 2026-12-07: 228 claim files (24 accepted, 167 pending, 37 rejected).
Splits added `pending_f62915c2`, `pending_0080c706` and `pending_ac50f3bd`; duplicates from the splits were rejected (R0032, R0033).
C0025 to C0029 restated studies cited by the Legius 2021 consensus paper, so they were demoted: four are pending secondary leads again (with their history intact), and C0028, whose source is a book chapter with no PMID, was rejected (R0037).

## A9. Work that follows from Part A

This work is done in PR #187 (issue #186), in four steps and a set of claim judgments.

- **Spec and validator:** `claims/schema.json`, `claim_contract.yaml`, `evidence_rubric.yaml` and the validator carry the history sections, the context fields, `knowledge_level`, `agent_type`, ECO evidence types and PMID/DOI identifiers, and have no `graph_representation`.
- **Skills:** Dirk records context text, `knowledge_level` and history; Otto grounds the context identifiers and the ECO terms; Archie checks them at verification.
- **Tooling:** `scripts/variant_normalizer.py` and `scripts/identifier_lookups.py`.
- **Backfill:** `scripts/backfill/` rebuilt the history, `source_date`, `agent_type`, ECO terms, identifiers and organism text for every claim; Dirk then set `knowledge_level` on all claims and the evidence type and context where the text needed a judgment, and split C0032 and `pending_9f1fe472`.
- **Review-derived claims:** 109 pending claims are secondary leads (issue #132): 53 from the ACMG guideline, 51 from the Gutmann Primer and 5 from the Legius consensus paper, capped at strength 2 until they are checked against the cited primary paper.

---

# Part B — The Graph

Core graph decisions (`G1`–`G6`, `G9`, `B6`) are settled and implemented in `scripts/build_ladybug.py`; remaining open items (`G7`, `G8`) are marked below.
The sections below describe what exists, then the questions that remain.

## B1. Database — Decided (ADR: Neo4j retired in favor of LadybugDB, 2026-12-28)

**Decision:** Neo4j Community 5.x (`bolt://localhost:7687`) has been retired. Embedded **LadybugDB** (`knowledge-graph/nf1_kg.lbug`) is the sole compiled knowledge graph backend, rebuilt deterministically from `knowledge-graph/seeds/` and `claims/accepted/*.json` via `scripts/build_ladybug.py`.

**Rationale:**
- Zero Docker containers, zero JVM daemon, and zero database credentials (`NEO4J_PASSWORD` eliminated).
- Fast deterministic full rebuilds (~35–40s with `--fts` BM25 full-text search index and all 14 verification checks; atomic swap into `knowledge-graph/nf1_kg.lbug`).
- Full Cypher compatibility with our per-label node tables and `REL TABLE GROUP` edge schema (`node_schemas.yaml`, `edge_constraints.yaml`), queryable by agents via `scripts/mcp_oracle.py` and directly in Python.
- Only Kim rebuilds the live graph; historical Cypher migrations 001–013 are retired in git history and never replayed (G9). No new node label or edge type without a GitHub issue and Rey's approval.

## B2. What exists today — under review

This is the current implementation, listed so we can see what we are deciding about.

**13 node labels** (`node_schemas.yaml`): `Gene`, `Protein`, `Pathway`, `Mutation`, `Phenotype`, `Disease`, `Drug`, `ClinicalTrial`, `Publication`, `Claim`, `CellLine`, `AnimalModel`, `Dataset`.

**19 edge types** (`edge_constraints.yaml`): the biological predicates `ENCODES`, `ACTIVATES`, `INHIBITS`, `TREATS`, `BENEFICIAL_IN_MODELS_OF`, `TARGETS`, `CAUSES`, `GENE_ASSOCIATED_WITH_CONDITION`, `HAS_PHENOTYPE`, `PART_OF`, `HOMOLOGOUS_TO`, `FOUND_IN`, `HAS_ADVERSE_EVENT`, each mapped to a Biolink predicate, and the claim structure edges `HAS_SUBJECT`, `HAS_OBJECT`, `EXTRACTED_FROM`, `SUPPORTS`, `CONTRADICTS`, `VALIDATED_IN`.

**Two layers of representation.**
An accepted claim with a triple becomes a `Claim` node with `HAS_SUBJECT` and `HAS_OBJECT` edges to its entities, plus one coalesced typed edge between the entities (for example `Drug -[:TREATS]-> Disease`).
The coalesced edge is keyed on subject, predicate, object and `result_polarity`, and lists the supporting `claim_ids`.
This is the RTX-KG2 pattern.
A claim without a triple gets only the `Claim` node and `HAS_OBJECT` edges.
The `ABOUT` edge is retired.

**Seeds.**
`knowledge-graph/seeds/` creates about 41 nodes and 17 relationships with no claim behind them: ontology scaffolding plus the two FDA approvals (selumetinib 2020-04-10, mirdametinib 2025-02-11), which were decided in #157 to stay as seed facts.

**Context.**
`scripts/build_ladybug.py` copies context fields from the claim file onto the `Claim` node (`G2b`, `node_schemas.yaml` v2.1); summary edges do not carry context.

## B3. Epistemic states — Proposed (earlier thinking)

A missing edge is ambiguous: untested, tested with no effect, refuted, or a paper we have not processed.
Treating all four as "no edge" destroys information.
We distinguish:

| State | Representation | When |
|---|---|---|
| **Asserted** | `Claim` node with `status: accepted`, entity links, coalesced direct edge | Rey accepts |
| **Refuted** | Not written to the graph for now (G5a); the claim stays in the claim files | Rey rejects as `biological`, or Archie returns CONTRADICTED |
| **Untested** | No claim. If RTX-KG2 also has no edge, genuinely untested; if it has one we have not processed, a pipeline gap | — |

A biological rejection records what has been ruled out and what not to re-derive; it stays in the claim files, and G5a leaves it out of the graph until a case needs it.
Gap-map queries (every gene–disease pair: asserted, refuted, or silent) are a later use.

## B4. What the graph is for

The published biomedical graphs are used mainly to generate hypotheses and answer questions with evidence behind each answer.
Demonstrated uses include drug repurposing (Hetionet's Rephetio scored 209,168 drug–disease pairs from path types; a literature-extended graph helped identify baricitinib for COVID-19), rare disease gene and drug prioritisation, and question answering over evidence-qualified edges (Translator).
Two query shapes recur: a pattern query for drugs touching two hypothesised mechanisms, and path counts between a drug and a disease.
Almost all existing graphs describe a current snapshot.
What we add is history, which also allows a retrospective test: what would the graph have suggested before a later result?

What the graph must support, as a working list: path queries over typed edges, evidence-qualified answers (every answer shows its claims and quotes), and "as of" queries (B6).

## B5. Open graph questions

**G1. Primary object — Decided (2026-12-10).**
Both, with the claim as the record and the entity-to-entity edge as a summary derived from the claims.
The claim files are the source of truth, and an edge is never edited by hand: if it disagrees with its claims, it is dropped and rebuilt.
Edge-only graphs (Hetionet, RTX-KG2) cannot hold per-claim context, per-claim history or claims without a triple (Part A).
Claim-only graphs (EvidenceNet, arXiv 2603.28325) make path queries between entities longer.
The edge type is the predicate of the claim's triple.
Evidence type, strength, context and history are properties of the claim, never of the edge.

*The translation from claims to graph.*
1. Only accepted claims enter the graph.
2. Entities are nodes, merged by their grounded identifier, so the same identifier is always the same node.
3. A claim with a triple produces one edge, typed by its predicate, between the subject and object nodes.
   Claims with the same subject, predicate, object and polarity share that edge.
   The edge lists its `claim_ids`, and any summary value on it (such as a claim count) is recomputed from the claims.
   Property graphs cannot link a node to a relationship, so the list is how an edge points to its evidence.
4. Context stays on the claim, not the edge.
   Claims from different organisms or assays share an edge, and a query that cares about context filters the claims.
5. A claim without a triple produces no edge and is linked only to its entities (G4).
6. The whole graph can be rebuilt from the claim files (G9).

**G2. How claims combine into edges, and context in the graph.**
Decided (2026-12-10): context does not affect which claims share an edge, so two claims with the same subject, predicate, object and polarity share one edge regardless of organism (G1 step 4).
A query for human-only evidence filters the claims.
Decided (2026-12-10): context is carried as properties on the `Claim` node, copied from the claim file with the same identifiers.
Biolink puts context on the statement as qualifier properties holding CURIEs (`species_context_qualifier`, `anatomical_context_qualifier`), not as nodes, and our Claim plays the role of the Biolink statement.
`organism_id` corresponds to the species qualifier, and `tissue_id` and `cell_type_id` to the anatomical one.
No new node type is added.
Decided (2026-12-10): the summary edge shows no context and carries only its `claim_ids`.
Edges are derived from the claim files, so a derived property can be added to the generator and rebuilt if a query ever needs it.
Decided (2026-12-10): the claim-to-entity link stays as built.
A claim with a triple gets `HAS_SUBJECT` to its subject and `HAS_OBJECT` to its object.
A claim without a triple gets `HAS_OBJECT` to every entity in its `related_nodes`.
`ABOUT` stays retired.
The 66 `ABOUT` links in the live graph are leftovers from migrations before 008, which added the new links and never removed them, and the `ABOUT` text in the `related_nodes` of 20 claim files is stale.
No migration cleans them up: the builder rebuilds the graph without them (`scripts/build_graph.py`, applied to the live graph on 2026-12-11), and the stale `related_nodes` text is fixed in the claim files.
If G4 shows `HAS_OBJECT` is misleading on claim-only claims, it changes there.
Decided (2026-12-10): the `Claim` node also carries `source_date` and `source_year`, copied from the claim file, so "as of" queries by paper date (B6) filter claims directly and an edge's `first_reported` is derived from the earliest `source_date` among its claims.

**G3. Seeds and node identity.**
Decided (2026-12-10), G3a: every entity node is keyed by its CURIE in one `id` property, with its name or symbol as a plain property, as in Biolink and RTX-KG2.
Today only Phenotype and ClinicalTrial are keyed by an identifier; Gene is keyed by symbol and the other entity labels by name.
The change touches `unique_on` in `node_schemas.yaml` (a governance PR), the seeds and the builder, and is made before the builder is written.
Seed nodes with no identifier, such as the RAS family and the PI3K/AKT/mTOR pathway, get one or are dropped, case by case.
Decided (2026-12-10), G3b: the seeds are scaffolding, and every evidential relationship comes from a claim.
The 7 definitional edges (1 `ENCODES`, 6 `PART_OF`) and the approval facts stay in the seeds.
The 10 evidential seed edges (2 `ACTIVATES`, 3 `INHIBITS`, 5 `ASSOCIATED_WITH`) each get a claim extracted from a source paper by Dirk, and each is removed from the seeds only after its claim is accepted, so the graph loses no mechanism path on the way.
Claim-backed edges have a quote and a date and so enter the "as of" slices.
This is option 2 of #179, and is scheduled after Part B, together with the builder.
The original question:
Seed nodes are keyed by name; claims use CURIEs.
A claim attaches to a seed node only if both resolve to the same node, and the two writer paths key nodes differently (#157).
The expectation is that seeds are largely overwritten by claim-backed content once the structure is settled; #179 tracks it.
The approval facts stay as seed facts.

**G4. Claim-only representation — Decided (2026-12-10).**
A claim without a triple stays a `Claim` node linked to its entities (G2c), found by entity or by `claim_type`, with its numbers in the text.
As of this date 37 of 52 accepted claims are claim-only: 28 ERN GENTURIS guideline recommendations, 7 selumetinib outcome measures, the yeast rescue experiment C0031 and the Legius diagnostic criteria C0036.
Most of the 189 pending claims without a triple are only ungrounded, so how many cannot form a triple is not known until grounding is done.
Biolink models numbers as study results (`has_percentage`, `has_count`) attached to the statement they support, and has no standard place for guideline recommendations.
Linking an outcome claim to the triple it quantifies, through the claim-to-claim `SUPPORTS` edge, is decided together with G5, because it is the same edge.
Measurement fields on the claim (value, unit, n) wait until a query needs numbers.
A claim-only claim that fits an existing predicate (for example C0017 and `HAS_ADVERSE_EVENT`) is looked at case by case, with no rule.

**G5. Refutation and reinforcement.**
Decided (2026-12-10), G5a: only accepted claims enter the graph, so a biologically rejected claim stays in the claim files and git history and is not written to the graph.
There are no biological rejections yet (all 37 rejected claims are structural), so nothing is lost; adding them later is a change to the builder and a rebuild (G9).
Decided (2026-12-10), G5b: `reinforced_by` and `contradicted_by` are properties of the `Claim` node, lists of PMIDs copied from the claim file, with no new edge types.
No claim has such an entry yet; edges to Publication nodes or between claims are considered if a query ever needs to traverse them, and not before.
Decided (2026-12-10), G5c: an outcome claim is not linked to the triple it quantifies.
Outcome claims from the same paper already share the entity nodes of that triple (C0011 and C0013 to C0018 against C0009 and C0010), so one query returns them together; a link would need a new claim-file field, and none is added.
The original question: how a biological rejection, `reinforced_by` and `contradicted_by` (A4) appear in the graph: an edge between claims, a property, or an event.

**G6. Provenance on edges — Decided (2026-12-10).**
Biolink requires `knowledge_level`, `agent_type` and a primary knowledge source on every edge.
We adopt the first two on claims (A6), and the summary edge carries nothing new, as with context (G2b).
If the graph is ever exported in a Biolink format, the exporter derives the three fields then: `primary_knowledge_source` is one fixed value for nf1-swarm, and the rule for an edge that merges an observation and an assertion is decided when an export exists.
Biolink's knowledge levels have no strict order, so no merge rule is written before it is needed.

**G7. Further Biolink alignment.**
Qualified predicates (predicate plus aspect and direction instead of a new predicate per case), the original wording of the source predicate, deprecation and replacement of nodes when terms merge or genes are renamed, and the schema version stored in the graph (RTX-KG2 does this).

**G8. Graph versus lookup database.**
The derived graph (embedded LadybugDB, `knowledge-graph/nf1_kg.lbug`) holds claims and entities; a SQLite lookup holds papers only.
The line between them is implicit (#174).

**G9. Can the graph be rebuilt from the claim files? — Decided (2026-12-10), built (2026-12-11).**
Yes: the graph must be buildable from the claim files (with the seeds), so the claim files are the single source of truth and the graph is a derived view.
The migrations stay as the record of how the graph was built, and matter less once the build process is established.
As new knowledge arrives the graph is rebuilt, and each build is a version, so the history of the graph is kept.
This is the RTX-KG2 convention, where each build is versioned and regenerated.
Verified: two builds from an empty database are identical, `build_ladybug.py --check` reports whether the existing `.lbug` file equals a fresh build, and the live graph was first built deterministically on 2026-12-11 (and standardized solely on LadybugDB on 2026-12-28).
A new accepted claim reaches the graph at the next rebuild; there is no incremental writer.
A version is a git tag on the claim files and the builder, with the build deterministic, so a version is rebuilt from the tag; this borrows the RTX-KG2 convention of versioned builds.
When to tag is not decided yet: the project is in alpha, and versioning is done simply when the time is right, with no trigger or harness now.

## B6. Time — Decided (2026-12-10)

**Decided (A3):** every claim is dated by its paper.

**Decided (2026-12-10): two clocks, no history inside the graph.**
The paper clock is in the graph: the `Claim` node carries `source_date` and `source_year` (G2d), an edge's `first_reported` is the earliest `source_date` among its claims, and values such as `opposing_claim_count` are recomputed from the claims at build time.
The curation clock ("what had we accepted on date D") is answered by rebuilding the graph from the claim files as they were at the git commit of D (G9).
A filter on `curation_history` dates alone is not exact, because claim files are edited in place and the old wording is not kept in the history.
No `ClaimEvent` nodes, dated edge versions or snapshot storage are added.
A claim's own history is read from its claim file.
What this cannot do is a live query over how claims evolved, such as acceptances per month; that means building graphs at several dates or running a script over the claim files.
Because the graph is rebuilt, `ClaimEvent` nodes can be added later without losing anything.
The candidates below are kept as the record of what was considered.

**Open: how do we answer "what did we have accepted on date D?"**
The paper date says what was known by year X.
It does not say when we accepted, rejected or resurrected a claim.
Three candidates:

1. **`ClaimEvent` nodes.**
   A small record per state change, attached to the claim, with `event_type`, `date`, `agent`, an optional `reason` and the `pmid` that triggered it:
   ```
   (c:Claim)-[:HAD_EVENT]->(e:ClaimEvent {event_type, date, agent, reason, pmid})
   ```
   `event_type` takes the curation vocabulary of A4.
   Example sequence: extracted → grounded → accepted → rejected (biological) → resurrected (new evidence).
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

These were not exclusive; the decision above follows from G1 and G9 and chooses none of them.

Questions that were open under this heading, and how the decision answers them:
- **Edge dates.**
  An edge has a derived `first_reported`, the earliest `source_date` among its claims.
- **Edge properties that hold today's value** (`opposing_claim_count`, confidence).
  They are recomputed from the claims when the graph is built, so a rebuild at an older commit gives the value as of then.
  `opposing_claim_count` is a legacy edge field. Stan’s synthesis does not write graph properties.
- **Which clock an "as of" query uses by default.**
  The graph carries the paper clock, and `scripts/graph_as_of.py` (#169, merged) slices it by year, with seed edges dated by `approval_date`.
  The curation clock is a rebuild at a past commit.
- **Definitional versus evidential edges.**
  Timeless edges versus edges that need a dated claim: left to G3.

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

- Changes to `scientific-governance/` (rules, validation harness, approved snapshots), `claims/schema.json`, `assertions/schema.json`, `benchmarks/mcp-oracle/questions/approved/`, `DESIGN.md`, and `.github/CODEOWNERS` need a PR; the pre-push hook (`scripts/refuse_main_push.sh`) refuses a direct push to `main`.
- CI (`ci.yml`) runs `claim_validator.py`, pytest suites, and `approval_checker.py` on every push to `main` and on manual dispatch; `daily-health.yml` re-runs them daily.
  Pull-request-triggered workflows run targeted checks (`pr-agent.yml` auto-review, `biolink-mappings.yml`, `cited-pmids.yml`, and Discord PR notification), while full `ci.yml` runs on push to `main`, so run `scientific-governance/claim-validation-harness/run_tests.sh` and `uv run pytest tests -q` locally before opening a PR.
- Agents write test DATA (new CSV rows, new YAML blocks), never harness code.

## Schema versioning

Numbered Cypher migrations `001`–`013` are retired in git history and are never replayed (`G9`).
LadybugDB node and relationship tables are generated directly from `scientific-governance/scientific-claim-rules/node_schemas.yaml` and `edge_constraints.yaml` on every build.
`uv run --extra ladybug python scripts/build_ladybug.py --fts` deterministically rebuilds `knowledge-graph/nf1_kg.lbug` from `knowledge-graph/seeds/` and `claims/accepted/*.json`, runs all 14 verification checks, builds the BM25 FTS index, and atomically swaps the file into place.
