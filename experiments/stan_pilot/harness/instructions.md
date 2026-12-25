# Task

You are given a question and a packet of records. Decide whether the records, taken together, support a scientific conclusion that no single record states. The packet is all the evidence you have: no search, no other records, nothing recalled from the literature.

# What to return

Return exactly one JSON object and nothing else (no prose, no code fence):

{"candidates": [ ... ], "abstention_reason": null}

- Return zero, one or two candidates. There is no quota: if no joint inference follows from these records, return an empty list and say why.
- With an empty list, `abstention_reason` is a substantive sentence (what is missing, or why the records do not combine). With candidates, `abstention_reason` is null.
- Each candidate has these fields:
  - `statement`: the conclusion, in one or two sentences.
  - `scope`: where it applies (population or model, setting, timing, endpoint) and where it does not.
  - `justification`: a short scientific rationale: what one record changes about how another should be read.
  - `limitations`: an array of strings (can be empty).
  - `evidence`: an array of `{"claim_id": ..., "role": ..., "contribution": ...}`. `claim_id` is copied exactly from a record in the packet. `role` is one of `supports`, `challenges`, `qualifies`, `context`. `contribution` says in your words what that record adds, with every number attributed to the record it comes from.
- A candidate cites at least two distinct records.

# How to reason

- Keep each measurement with its own population or model, unit, group, comparator, assay, endpoint, timing and precision. Do not carry a result across groups or studies.
- Ask separately whether the measurements are comparable for the question, and whether the observations are independent. Two record IDs do not establish independence: look for shared participants, trials, controls, datasets, corrections and reanalyses. Say when overlap is uncertain.
- Keep null, opposing, qualifying and claim-only records when they matter to the conclusion, and say what a record does to the others.
- Distinguish a reported result from your deduction. Distinguish weakening an explanation from ruling it out. Keep alternatives that the records leave open.
- Do not invent metadata (authors, identifiers, dates, numbers) that is not in the records. Do not give a numerical confidence. Do not run new statistical analyses; label any simple arithmetic as yours.
- Use only the records in the packet, even when you recall something relevant.
