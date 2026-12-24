# Stan, review before measurement · 1A

PI review draft for #5425; not agent instructions. Reviewed at `8acc4d1f54dc8293ce42b30c66c5df59b7579bc0`.

## Start with the decision, not the model

Can a reader tell whether a second result adds independent information about the same question? That is a useful service even if no result can be pooled. A source may be highly reliable for entity identity and irrelevant to independence. Keep RTX-KG2 as a reference for identifiers, relations and literature leads. Neither a match nor a missing edge adjudicates a biological claim.

## Read the handoffs in order

1. Otto’s `nf1-ground-claims/SKILL.md:25` records RTX sources and PMIDs in notes. `literature/rtx_kg2.py:84–107` counts returned resource entries separately from publication IDs. An exception and a successful empty lookup can both yield `[]`. Distinguish unavailable, no match and match before making a negative inference. No external calls are required for this review.
2. `claims/schema.json` calls `supporting_dois` **additional** papers and permits PMID and DOI. `literature_history` records reinforcement or contradiction separately. `scripts/build_graph.py` projects the history and combines matching edges. Edge membership and co-publication are leads, not observations. A study may have several publications and a publication may describe several experiments.
3. Graude’s `nf1-swarm-orchestration/SKILL.md:27,37,63` routes after Kim for three independent supporting DOIs. But determining independence is itself Stan’s work. The documented sequence assumes that someone has already performed the critical step. `scripts/workflows/claim_pipeline.py` has no explicit Stan stage; this is a routing instruction, not proof that a job ran.
4. `.hermes/profiles/stan/SOUL.md` starts from RTX. Stan’s `nf1-score-confidence/SKILL.md:16–35` starts from independent `supporting_dois`; the example checks array length. Neither defines the scientific comparison, how to count the source itself, or how aliases and shared populations are reconciled. The role skills above live under `.hermes/agentic_harness/skills/role_skills/<role>/`.
5. `METHODS.md:72–104` and Stan’s role specify threshold-triggered models. The skill also permits descriptive heterogeneity while requesting adjusted and unadjusted estimates in all cases. No reviewed conversion from those outputs to a common 0–1 value is specified there. A paper fetch is not effect extraction. Keep transparency and abstention; revisit the rest.
6. #6 and #7 established infrastructure. #83 records nine claims in a single study in an earlier snapshot; use that example to check reasoning, not to infer current membership. `DESIGN.md` A2 and A5 distinguish the relation, confidence and context. Preserve those distinctions.

## Questions carried into the audit

Does the nominal dispatch gate have inputs? How many distinct reports are visible without that gate? Where do apparent replications become ambiguous after considering context, study reuse and precision? Are gaps confined to early extraction vintages? Do not conclude that an empty field means an unsupported claim.
