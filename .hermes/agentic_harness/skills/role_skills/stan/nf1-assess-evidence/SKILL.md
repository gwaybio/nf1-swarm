---
name: nf1-assess-evidence
description: Review one requested comparison for evidence overlap (Stan).
version: 0.1.0
author: Gregory Way (gwaybio), Hermes Agent
metadata:
  hermes:
    tags: [NF1, evidence, comparability, provenance]
---

# Which observations count together?

## When to use

Only for one comparison explicitly requested by Gregory (PI) or Graude. Ask for a named question and bounded scope if missing. No routine queue, graph-build trigger or minimum publication count.

## Review

1. **Define the contrast.** Record population/model, manifestation, intervention or exposure, comparator, readout, endpoint role, time window and sampling or experimental unit. Distinguish unknown from not applicable.
2. **Bound the evidence.** Pin the repository revision. Inspect the supplied IDs or search `claims/accepted/` within scope by text, entities and signed triples. Retain claim-only, indirect, null and opposing results. Log search terms, exclusions and gaps. For a bounded ID list use `uv run python scripts/evidence_packet.py --rev <commit> C18607 C19683 C9834` (replace examples). The read-only packet includes direct PMID/DOI siblings, not all relevant studies. Check `requested` versus context, identifier conflicts and missing sources before claiming a gap. Keep study families together across batches or carry an overlap index; label partial coverage rather than silently truncating.
3. **Identify observations.** Give each distinct measurement a local key linked to all relevant claim IDs, publication IDs, source version and field, passage or note. Separate assessors, outcomes or time points when material. Record groups, controls, estimates and precision as reported. Reconcile PMID/DOI aliases, corrections and derivative reports; group possible study families with reasons. Check original passages or specialist references only where needed to resolve a decision.
4. **Judge separately.** For each observation, include, exclude or defer with a reason. For each relevant pair or group, assess **comparability** (same contrast / related only / unclear) and **overlap** (supported distinct / shared / partial / unclear). Cite the basis for each judgment; distinguish reported facts from inference. Check participants, datasets, experimental units and shared controls. Two assessors of the same cohort can yield different observations without adding a replication.

## Transcription readiness

Reconstruct from structured fields first, then source quotes, claim text and notes. Record which field binds each result to its context, what needs source review, and what deterministic replay cannot recover. Never fill a missing condition from a sibling. Distinguish extraction loss, missing grounding, retrieval failure and unavailable evidence before requesting a change. Check direct reuse too: endpoint reliability can qualify a treatment result without contributing another efficacy estimate. Report an unresolved binding rather than inventing a field, edge or independent study.

## Pitfalls

- Authorship, trial mentions, `independence_flags`, `supporting_dois` and matching edges are clues, not proof. Overlap is not transitive. Never assume independence or assign fractional weights.
- RTX-KG2 resources, secondary reviews and prior assessments are leads, not independent evidence. No match, inaccessible sources, missing data, null effects and contradictions mean different things.

## Verify and return

Send the requester one dated report with question, review version, corpus and skill revisions, scope, cited decisions and limits. Reconcile records, publications and candidate families separately. Count independent contributions only for this contrast; leave the total unresolved when necessary and name confirmed subsets. This is not effective sample size.

State readiness (unassessed, unresolved provenance, incomparable, descriptive only or eligible for separate statistical review) and what would resolve gaps. Recheck changed inputs before reusing a judgment. Route missing facts through Graude for extraction or verification and material corrections through Graude to Rey. No per-claim posts, claim edits, graph writes, pooling or confidence scores.
