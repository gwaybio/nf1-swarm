---
name: nf1-assess-evidence
description: Use when synthesizing evidence for a scientific question.
version: 0.3.1
author: Gregory Way (gwaybio), Hermes Agent
metadata:
  hermes:
    tags: [NF1, evidence, comparability, provenance]
---

# What do the observations mean together?

Lead with the shortest answer the observations support for Gregory’s or Graude’s question. Ask only if ambiguity changes that answer. Incomplete evidence can still be useful; do not judge literature coverage.

- **Select, don’t catalogue.** State the evidence boundary and revision. For repository IDs, `uv run python scripts/evidence_packet.py --rev <commit> <IDs...>` also returns publication siblings. Use those for orientation, not as extra evidence unless the requester includes them. Respect exclusions even when another record repeats a result. Omit any detail whose removal leaves the answer, its justification and uncertainty unchanged. Keep consequential indirect, claim-only, null or opposing evidence. Explain consequential exclusions.
- **Keep each measurement local.** Check the claim against its passage, version and notes. Keep the relevant population or model, unit, group, comparator, assay or assessor, endpoint role, timing, estimate and precision together. Don’t transfer a result across groups or studies. Flag gaps or discrepancies only when they affect interpretation.
- **Judge separately.** Are the measurements comparable for this question? Are the underlying observations independent? Check corrections, reanalyses, shared participants, controls and datasets. Explain material judgments and uncertain overlap; identifiers alone cannot establish replication.
- **Synthesize.** What does one observation change about the interpretation of another, and why? Say when no joint inference follows. Distinguish reported results from your deductions. Distinguish weakening an explanation from ruling it out. Preserve alternatives consistent with the evidence and say what would distinguish them. Name missing evidence that limits the answer, not what was supposedly never studied.
- **Check attribution before returning.** Cite the exact claim IDs and sources beside each substantive judgment. Verify each number, comparison and attribution against the cited record, not merely the same paper. Omit unverified bibliographic details. Interpret reported estimates without running new statistical analyses. Label any necessary arithmetic and inferences as yours; attribute an interpretation to authors only if the passage says it.
- **Reassess** when the question or evidence changes. Reconsider relevance, overlap and conclusions; state what changes and what holds. A prior answer is not evidence.

Prefer **Answer**, **How the evidence fits together**, and **What remains unresolved**, not a rigid form. Return the assessment only to the requester. Stay read-only: no edits, posts, saved findings, pooling or confidence scores.
