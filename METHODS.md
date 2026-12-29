# Methods — nf1-swarm

This document describes the methodological foundations of the nf1-swarm knowledge graph
pipeline and situates our approach relative to the state of the art.

---

## Claim extraction

### FETA two-stage protocol

The extraction protocol follows FETA (First Extract, Tag Afterwards) [1].

Stage 1 (Dirk) identifies candidate claim sentences from full text (PubMed/PMC
Open Access XML or local PDFs) using heuristic pattern matching followed by LLM
review. For scanned historical PDFs lacking selectable text, extraction runs
through `marker-pdf` OCR, and Archie can audit disputed quotes or numbers
directly against rendered PDF page images. No ontology grounding happens at
Stage 1 — LLMs hallucinate ontology identifiers when asked to extract and ground
simultaneously [1].

Stage 2 (Otto) grounds each extracted entity to a canonical CURIE using the
**SRI Name Resolver** and **SRI Node Normalizer** — constrained by the
priority-ordered Biolink/RTX-KG2/Monarch prefix allowlists in
`scientific-governance/scientific-claim-rules/node_schemas.yaml` (v2.1) —
alongside **RTX-KG2 TRAPI** [3] for edge-existence and corroborating source-count
checks, with a self-verification step to confirm every CURIE resolves to the
intended concept.

### Evidence retrieval and verification

The extract → verify → curate pipeline structure follows SciClaims [2],
which integrates claim extraction, PubMed evidence retrieval, and LLM-based
SUPPORT/REFUTE/NEI verdict into a single system. This pipeline uses separate
agents (Dirk, Otto, Archie, Rey) for each stage rather than a single model.

### Comparison to other approaches

| Method | Reference | Our use |
|--------|-----------|---------|
| FETA | Shlyk et al., HeaLing 2026 [1] | Extraction protocol |
| SciClaims | Ortega & Gómez-Pérez, EMNLP 2025 [2] | Pipeline structure |
| SemRep/SemMedDB | Kilicoglu et al. [5,6] | Predicate vocabulary; deprecated Dec 2024 |
| BEL | OpenBEL Community | Optional `bel_notation` field |
| Biolink Model | NCATS Translator | Edge type vocabulary |

### Pipeline design

The pipeline couples FETA extraction (Dirk/Otto) with claim verification
(Archie), PI-level curation (Rey), and deterministic full-graph rebuild from
accepted claims into the embedded **LadybugDB** graph
(`scripts/build_ladybug.py`, `knowledge-graph/nf1_kg.lbug` with BM25 full-text
search) by Kim. Downstream retrieval uses the read-only **MCP Oracle**
(`scripts/mcp_oracle.py`, querying LadybugDB directly). Stan is outside
that per-paper pipeline: Gregory or Graude can ask Stan to derive Assertions
from accepted claims, and Agnes curates them.

---

## RTX-KG2 as a reference

> Chamberlain MT et al. "RTX-KG2: a system for building a semantically standardized
> knowledge graph for translational biomedicine."
> *BMC Bioinformatics* 2023. PMID: 36604637

RTX-KG2 integrates 73+ sources (SemMedDB, UniProt, DrugBank, ChEMBL, DisGeNET,
OMIM, Orphanet, HPO, Reactome, GO, GTEx, STRING, and more) into a single
Biolink-compliant graph queryable via TRAPI at `https://kg2cploverdb.transltr.io/query`.

Otto uses SRI Name Resolver and SRI Node Normalizer for entity grounding,
subject to the allowed prefixes in `node_schemas.yaml`. RTX-KG2 [3] can suggest matching relationships and source publications.
Record those leads separately from evidence of independent replication. Resource
entries may refer to the same study. An empty client result can reflect a failed
lookup; it does not establish that a relationship is absent or novel.

**Periodic validation:** Because RTX-KG2 represents the aggregate literature up to
its last build, we periodically re-run Otto's grounding on accepted claims to catch
any CURIE deprecations or ontology term merges.

---

## Deriving Assertions

An Assertion is the best current answer to one scientific question, drawn from the accepted claims that bear on it.
It carries a conclusion, the scope it holds in, a verdict saying how sure we are, the argument, and the claims behind it.
The verdict is one of `established`, `supported`, `conflicting`, `refuted` or `insufficient`, and Stan chooses the weakest one the evidence allows.
This follows the practice of curated resources that bound a question first and then grade the evidence against it, rather than searching for conclusions that happen to span papers: ClinGen scores a gene-disease relationship, and CIViC scopes an Assertion around a molecular profile, disease and clinical significance.

Questions come from three places: Gregory or Graude asks one, a paper's discussion names what remains unknown, or the corpus itself shows two studies of the same thing disagreeing.
A question the evidence cannot answer is recorded as a gap rather than answered weakly.
Stan builds a baseline set in waves across the accepted claims, and adds to it in response to questions or new claims.
He finds claims with `scripts/group_claims.py`, by text search, shared entities, study, graph paths, similarity or clustering, and records the method, arguments and commit with each Assertion.
The retrieval is repeatable; Stan's reasoning can vary between runs.

Stan selects observations that change the answer or its limits, including claim-only, null and opposing results.
The question determines relevance; an incomplete set can still support a bounded answer.
Pin the accepted records and preserve each measurement’s source passage, experimental context and uncertainty.
Publication siblings provide context, not automatic additions to the evidence set.

Comparability and independence are separate judgments.
Two assessors can measure the same cohort, and independent studies can address different endpoints.
Check corrections, reanalyses, reused samples and shared controls; report unresolved overlap as unknown.
Explain how observations change one another’s interpretation and distinguish source reports from deductions, citing the specific claims for both.
When studies disagree, give the reason the claims show, in population, dose, endpoint or assay, and say plainly when they show none.
State plausible alternatives and what remains unresolved, without assessing literature coverage.
Stan returns proposed Assertions; Agnes, who did not write them, judges whether the conclusion follows, whether the scope and verdict match the evidence, and whether it duplicates one already accepted.
Two Assertions are the same when their conclusion and scope match, whatever claims or wording they use.
Accepted Assertions live under `assertions/accepted/<verdict>/A####.json` (and rejected ones under `assertions/rejected/AR####.json`), validated against `assertions/schema.json` and `scientific-governance/scientific-claim-rules/assertion_contract.yaml` and compiled into LadybugDB via `scripts/assertion_graph.py`.
Reconsider an Assertion when the question or its claims change.

Publication bias remains a concern [7,8,9], but neither a DOI threshold nor a
shared triple selects a statistical model. This review does not pool estimates,
write claims, change `evidence_strength` or populate `confidence_score`.

---

## Model selection and evaluation

Model-tier choices across pipeline stages (`scripts/workflows/stage_models.yaml`) are evaluated empirically rather than assumed. The baseline stability study in `experiments/model-tier-stability/` compares full-tier and lighter model tiers across synthetic rule-mutation trials and blind end-to-end paper replays to quantify acceptance, grounding latency, and curation-gate tradeoffs; harness changes are evaluated with `scripts/workflows/eval_harness.py`, and compiled-graph retrieval is tracked via `benchmarks/mcp-oracle/`.

---

## References

Full citation metadata for all referenced works is in `CITATION.cff`.

1. Shlyk D, Montanelli S, Mesiti M, Hunter L. "Mind Your Steps in Biomedical Named Entity Recognition: First Extract, Tag Afterwards." *HeaLing 2026*, pp. 127–141. DOI: [10.18653/v1/2026.healing-1.11](https://doi.org/10.18653/v1/2026.healing-1.11)

2. Ortega R, Gómez-Pérez JM. "SciClaims: An End-to-End Generative System for Biomedical Claim Analysis." *EMNLP 2025 Demos*, pp. 141–154. DOI: [10.18653/v1/2025.emnlp-demos.11](https://doi.org/10.18653/v1/2025.emnlp-demos.11)

3. Chamberlain MT et al. "RTX-KG2: a system for building a semantically standardized knowledge graph for translational biomedicine." *BMC Bioinformatics* 2023. DOI: [10.1186/s12859-023-05311-2](https://doi.org/10.1186/s12859-023-05311-2)

4. Salem NM, White E, Bada M, Hunter L. "GAPMAP: Mapping Scientific Knowledge Gaps in Biomedical Literature Using Large Language Models." arXiv:2510.25055 (2025).

5. Kilicoglu H. "Broad-coverage biomedical relation extraction with SemRep." *BMC Bioinformatics* 2020. DOI: [10.1186/s12859-020-3517-7](https://doi.org/10.1186/s12859-020-3517-7)

6. Kilicoglu H, Shin D et al. "SemMedDB: a PubMed-scale repository of biomedical semantic predications." *Bioinformatics* 2012. DOI: [10.1093/bioinformatics/bts591](https://doi.org/10.1093/bioinformatics/bts591)

7. Ioannidis JPA. "Why Most Published Research Findings Are False." *PLOS Medicine* 2005. DOI: [10.1371/journal.pmed.0020124](https://doi.org/10.1371/journal.pmed.0020124)

8. Bartoš F et al. "Footprint of publication selection bias on meta-analyses in medicine, environmental sciences, psychology, and economics." *Research Synthesis Methods* 2024. DOI: [10.1002/jrsm.1703](https://doi.org/10.1002/jrsm.1703)

9. Langan D et al. "Rethinking publication bias analysis methods in clinical meta-analyses." PMC13244164 (2026).

10. Gargano MA et al. "The Human Phenotype Ontology in 2024." *Nucleic Acids Research* 2024. DOI: [10.1093/nar/gkad1005](https://doi.org/10.1093/nar/gkad1005)
