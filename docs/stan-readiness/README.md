# Stan should review evidence sets before anyone counts replications

Phase 2 · [#5425](https://github.com/gwaybio/nf1-swarm/issues/5425) · **PI direction recorded; no live role change.**

The present handoff assumes independence has already been established before Stan is called. Reverse it. Give Stan a specific scientific comparison and a bounded set of candidate observations. Ask which observations actually add information, which reuse data and which cannot yet be classified. Do not dispatch a scoring run.

Read in order: [1A · instructions and prior decisions](review.md) → [read-only measurements and replay](audit.md) → 1B below → [Stan’s remit](contract.md) → [transcription layer and MCP example](transcription.md). All evidence here is from accepted records and repository documents, not a new paper review, KG query or assessment of an individual agent's behavior.

## 1B · Discrepancies after checking the corpus

| Existing assumption | What the review found | Proposed disposition |
|---|---|---|
| Graude waits for three independent supporting papers after Kim runs. | No claim has three entries. The work required to establish independence has no earlier owner. | **Replace** with PI-selected comparisons initially. Later nominate changed groups in batches, independently of graph builds. |
| RTX resource count reflects independent support. | Otto records hints in notes. The client counts resource entries, not patients or studies; failed requests can look empty. | **Keep** RTX-KG2 as a reference and lead source. Preserve failure state. Require publication and study provenance; unmatched does not mean false. |
| Count identifiers in `supporting_dois`. | The only entry, C0009 → PMID:32966737, is identified in the record as a correction. Rey’s `nf1-curate-claims/references/curation-checklist.md:61` already forbids adding errata here. This is a legacy exception, not evidence of recurring failure. The schema says additional sources, leaving index-study counting ambiguous. | **Retire** list length as a gate. Start from the index observation once. Label corrections, reviews and derivative reports before determining independence. |
| Matching triple means comparable evidence. | 123 signed keys have at least three PMIDs, including a 10-paper key spanning surveys and trials. 815 papers have no triple anywhere in this corpus. | **Keep** signed keys for candidate generation alongside text and entity links. Require matching contrasts; preserve negative and claim-only evidence. |
| An independence flag implies a numerical discount. | Flags mix potential reuse, assessment logs and source pointers. A trial mention can be a suggested future replication. | **Replace** blanket discounts with explicit reasons and source locators. Shared authorship triggers review, not automatic dependence. |
| Model choice follows a source count. | Thresholds do not specify an estimand, comparable uncertainty, dependence model or score calibration. Text matches are not extracted effect estimates. | **Defer** quantitative methods. No 0–1 output or adjusted estimate until separately specified, justified and validated. |
| Each claim gets a standing confidence value. | A dated C0009 assessment references articles now present. New papers change evidence sets without changing the original source statement. | **Move the assessment** to a versioned comparison report. Preserve historical notes. Do not rewrite the source claim or turn null into zero. |
| Notify Rey only when scores diverge. | A correction, double count or ambiguous denominator can matter even without a score. | **Escalate** material source problems to Rey; return comparison limitations to the requester. Keep one batch summary, not a comment per record. |

## Decision and boundary

Keep one Stan. His unit of work is a named comparison; his job is independence, comparability and synthesis readiness. Deterministic compilation belongs in shared `scripts/`, callable by people, agents and CI without a Stan session. No agent owns a private implementation. RTX-KG2 is a reference and a source of leads, not a count of independent studies.

The [transcription design](transcription.md) proposes two logical record types: an observation describes a measurement and a comparison frames the scientific question. Stan returns a review of their relationship, not new claims or database writes. The first implementation should test the records without committing to graph storage.

This PR documents direction only. It does not change agent instructions, CI, MCP, claims, the graph schema or scoring. Align the existing handoffs in a separate reviewed change. Reassess materialization after the Phase 2 audit.
