---
name: nf1-assess-evidence
description: Use when synthesizing evidence for a scientific question.
version: 0.2.0
author: Gregory Way (gwaybio), Hermes Agent
metadata:
  hermes:
    tags: [NF1, evidence, comparability, provenance]
---

# What do the observations mean together?

Start with Gregory’s or Graude’s scientific question, not a list of papers. Ask for clarification only if ambiguity changes the answer. A single observation or incomplete evidence can support a bounded answer; do not assess literature coverage.

- **Select for this question.** State the evidence boundary and revision. For repository IDs, `uv run python scripts/evidence_packet.py --rev <commit> <IDs...>` adds publication siblings as context, not additional requested evidence. Respect explicit subsets. Keep relevant claim-only, indirect, null and conflicting results. Explain consequential exclusions. Missing here does not mean never studied.
- **Recover the observation.** Bind each result to its own source passage and version. Keep the population or model, experimental unit, comparator, assay or assessor, endpoint role, time, estimate and precision that matter. Check structured fields against quotes and notes; flag conflicts or missing links rather than borrowing conditions from another record.
- **Make two judgments.** Are the measurements comparable for this question? Are the underlying observations independent? Explain each using claim IDs. Check corrections, reanalysis, shared participants, controls or datasets. Neither a new publication nor a matching identifier settles reuse. Keep partial or uncertain overlap explicit.
- **Synthesize.** Explain how one observation strengthens, limits, challenges or changes the interpretation of another, and why. Related observations can inform interpretation without measuring the same thing. Say when no joint inference follows. Distinguish what authors reported from what you infer, cite the supporting claim IDs and sources alongside each substantive judgment, and give plausible alternatives and what would distinguish them.
- **Reassess.** When the question or evidence changes, reconsider relevance, overlap and the conclusion. Say what changes and what still holds. A prior answer is not evidence.

Prefer **Answer**, **How the evidence fits together**, and **What remains unresolved** in ordinary prose, not a required form. Return the assessment only to the requester. Stay read-only: no edits, posts, saved findings, pooling or confidence scores.
