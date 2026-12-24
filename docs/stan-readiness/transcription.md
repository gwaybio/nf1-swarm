# Transcription: what gets built, and who decides?

**Proposal for #5425 and #5426.** A user should be able to ask, “Does this second result give us another independent test of the same outcome?” and inspect the answer down to the original passage. No graph migration, new agent, or new MCP tool is required to test that idea.

## Two logical records, one review

**Observation** is the proposed reusable unit of the second layer: a particular measurement or contrast in a specified population or system. Separate outcomes, assessors, subgroups and time points when they change interpretation. One claim may describe multiple observations. Multiple claims may describe one observation; retain all their source links and the reason for grouping. Neither the claim nor the observation is automatically a unit of replication.

**Comparison** is the question being asked of a set of observations. Specify population or model, manifestation, intervention or exposure, comparator, readout, time window and unit. Mark unknowns and distinguish them from not applicable. A single-arm observation need not have a control. A measurement can belong to several comparisons without copying it.

**Review** is Stan’s versioned judgment, not a third biological entity. Record inclusion, exclusion or uncertainty per observation **for this question**. Record overlap separately for each relevant pair or shared group, with reasons and source locators. Do not put `independent: true` on an observation: A may overlap B and be unrelated to C. A study family is a provenance grouping, not a guarantee of common participants. Do not infer that overlap is transitive.

## Processes and ownership

```mermaid
flowchart TD
    P[Publication] -->|existing extraction and curation| C[Accepted claims]
    C -->|shared scripts: select and transcribe| O[Observation candidates]
    Q[Named comparison] -->|shared scripts: define scope| B[Bounded review packet]
    O -->|shared scripts: group and cite| B
    B -->|Stan: assess comparability and overlap| R[Review with reasons]
    R -->|shared scripts: validate and join| V[Versioned comparison view]
    V -->|read-only MCP: explain and trace| H[Human or agent]
    V -. optional later projection by graph builder .-> G[Derived graph layer]
```

- **Shared `scripts/`:** read a pinned accepted corpus; identify candidates from signed triples, text and entity links; retain claim-only and opposing evidence. Apply explicit mappings, not guesses. If text cannot be split reliably, surface the unresolved span for review. Never require a model call for replay. Anyone, including CI, can run the compiler and validator. CI must not create a scientific judgment.
- **Stan:** review only ambiguous membership, units, comparability and evidence dependence. Return a small decision record citing the relevant claim and field. Use `not assessed` before review; never silently default to independence. Corrections go back through existing curation. No private scripts, graph writes, new population-wide prompt or scoring.
- **Graph builder:** if approved later, project validated records into both backends using the same rules. **MCP:** read that same view or projection; do not start an agent, write a decision or recompute independence on a query.

## How this attaches to the existing graph

These are proposed local logical names, **not** approved Biolink predicates or deployed labels. The arrows below are graph navigation, unlike the process arrows above.

| From | Relationship | To | Meaning |
|---|---|---|---|
| Observation | `DERIVED_FROM` | existing Claim | Many-to-many; retain claim ID, source field or passage, mapping basis and input version. |
| Claim | `EXTRACTED_FROM` | existing Publication | Reuse the existing source path; no parallel publication copy. |
| Claim | `HAS_SUBJECT` / `HAS_OBJECT` | existing entities | Preserve grounded biological context even without a summary triple. Do not transfer all claim entities to each sub-observation. |
| Observation | `IN_TRIAL` | existing ClinicalTrial, if verified | Use the governed identifier such as `CLINICALTRIALS:NCT00853580` only for verified membership. An incidental text mention is insufficient. No dummy trial for an unknown or nonclinical study. |
| Comparison | `CONSIDERS` | Observation | A candidate, not an endorsement. A reviewed view joins disposition, rationale and review version. Retain excluded candidates for explanation. |

Start with **zero new physical nodes**. Use a portable observation list, comparison definition and review records. Materialize `Observation` first only if reuse across queries warrants it. Materialize `Comparison` only for durable, repeatedly traversed questions; an ad hoc query need not leave a node behind. Keep overlap decisions keyed by comparison, member IDs and review version. No all-pairs edges, new cohort ontology or `Finding` node by default. Findings would be a later synthesis layer, not observations renamed.

Preserve existing CURIEs. Record standard mapping, mapped extension, local or unresolved explicitly. Before adding physical labels or edges, require a governance PR covering schema, constraints, provenance, backend parity and exclusion from ordinary biological path traversal. A derived record cannot become a new source of support for its own inputs.

## Reproducibility and invalidation

Use stable local IDs for observations, explicit source locators and versioned membership. Do not use display names or positions in a result list as identity. Version the question separately from the evidence set. Keep the corpus revision, relevant input digests, rule version and review reference together. Reordering input cannot change membership. New or corrected evidence invalidates affected membership decisions; preserve the old review but label it stale. A split or merge must not inherit the prior decision automatically. No historical answer from a current-only review.

## What MCP would show

For a first interface, let `search_claims` optionally return observation references. Given a saved comparison, a read-only lookup could return the question, coverage, grouped observations, review status, overlap explanations and claim IDs. An existing entity neighborhood could link to those saved comparisons. Keep claim retrieval unchanged by default. Do not count mentions in a ranked page as a complete evidence set. A dedicated comparison tool is justified only if repeated use needs it.

**Example 1 · one claim, two assessments.** C18607 (PMID:42394972) reports 13/16 responses by investigators and 10/16 by independent central review. The same 16 participants supply both. A question about assessor differences retains two observations; a question about independent replication counts one cohort. Neither assessor is a new trial. The original claim remains untouched.

**Example 2 · multiple reports, one trial.** For sustained attention after 16 weeks, C17169 supplies the parent STARS contrast. C19682 is a baseline reanalysis and C19863 an ancillary maze outcome. Show why neither adds an independent sustained-attention estimate. C15730 mentions the trial as a future replication opportunity; do not link it as a participant report. The statement is limited to these reviewed records, not every study of cognition.

**First implementation gate:** replay those two fixtures from shared scripts with no graph, network or model. Check source traceability, stable ordering, held-out overlap judgments, incidental trial mentions, and invalidation after a source change. Compare an unreviewed run with a supplied review. Decide on nodes and MCP surface only after inspecting the output.
