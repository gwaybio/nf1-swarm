[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25840892-0284c7?style=plastic&labelColor=0f172a&logo=zenodo&logoColor=white)](https://doi.org/10.5281/zenodo.25840892)
[![Open-Access Corpus](https://img.shields.io/badge/Open--Access%20NF1%20Corpus-100%25%20Processed-16a34a?style=plastic&labelColor=0f172a&logo=openaccess&logoColor=white)](literature/papers_by_access_stacked.png)
[![Explore 3D Graph](https://img.shields.io/badge/Explore-3D%20Knowledge%20Graph-7c3aed?style=plastic&labelColor=0f172a&logo=wikidata&logoColor=white)](https://gwaybio.github.io/nf1-swarm/graph.html)
[![NF1 Block City](https://img.shields.io/badge/Overworld-NF1%20Block%20City%20%283D%2FVR%29-d97706?style=plastic&labelColor=0f172a&logo=threedotjs&logoColor=white)](https://gwaybio.github.io/nf1-swarm/city.html)
[![NF1 Authors](https://img.shields.io/badge/Observatory-NF1%20Authors-0891b2?style=plastic&labelColor=0f172a&logo=orcid&logoColor=white)](https://gwaybio.github.io/nf1-swarm/authors.html)
[![YouTube Shorts](https://img.shields.io/badge/Watch-YouTube%20Shorts-dc2626?style=plastic&labelColor=0f172a&logo=youtube&logoColor=white)](https://www.youtube.com/channel/UC79RWXmRCY8Gua2gpHdZG9Q)

# NF1 Swarm

An agentic AI swarm compiling the known history of NF1 (Neurofibromatosis type 1) biology and clinical outcomes into an auditable, evidence-graded, traversable knowledge graph.

> **🎉 Milestone — Full Open-Access Corpus Complete (`v1.0`):** We have finished processing the **entire Open-Access & PMC Author Manuscript NF1 literature** (`5,213+` papers, `41,911` accepted claims, `1,129` accepted Assertions; Zenodo DOI: [10.5281/zenodo.25840892](https://doi.org/10.5281/zenodo.25840892)). Next up: running all paywalled articles.

## Explore & Contribute

Whether you're an NF1 researcher, clinician, patient, student, or developer, you can explore the live knowledge base or help steer what the swarm investigates next:

| What you want to do | Where to go |
|---|---|
| **Start on the interactive landing page** | [gwaybio.github.io/nf1-swarm](https://gwaybio.github.io/nf1-swarm/) |
| **Explore the 3D / 2D Knowledge Graph** | [Interactive 3D/2D Graph Explorer](https://gwaybio.github.io/nf1-swarm/graph.html) |
| **Walk the Overworld Map (3D / WebXR VR)** | [NF1 Block City](https://gwaybio.github.io/nf1-swarm/city.html) — 7 claim-type boroughs, walkable multi-floor skyscrapers, and local Assertion construction parks |
| **Explore NF1 researchers & lab networks** | [NF1 Authorship Observatory](https://gwaybio.github.io/nf1-swarm/authors.html) — 3D co-authorship network, Assertion lab-independence audit, global map, and trainee spotlight |
| **Watch quick evidence-first explainers** | [NF1-Swarm YouTube Shorts](https://www.youtube.com/channel/UC79RWXmRCY8Gua2gpHdZG9Q) |
| **Ask an NF1 question (plain, zero-LLM search)** | [Boring Chat](https://gwaybio.github.io/nf1-swarm/chat.html) — deterministic BM25 search over curated Assertions & claims, with one-click question logging |
| **Ask an NF1 question (8-bit game)** | [NF1-Craft](https://gwaybio.github.io/nf1-swarm/game.html) — ask Villager Stan at his lectern (and look east for an Easter egg) |
| **Submit a scientific question directly** | [Open a `[QUESTION]` GitHub Issue](https://github.com/gwaybio/nf1-swarm/issues/new?template=question.yml) — ingested automatically into `questions/backlog.jsonl` for Otto, Stan, and Agnes |
| **Query the full graph with your own AI client** | [Connect the local MCP Oracle](#querying-the-graph-mcp-oracle) (Claude Desktop, Cursor, Antigravity) |

### Claim stats

<!-- STATS_START -->
| 🧬 Accepted claims | 🔗 Unique triples | ⏳ Pending claims | 📄 Papers processed | 🕐 Updated |
|:-----------------:|:-----------------:|:-----------------:|:-------------------:|:----------:|
| 41911 | 2430 | 0 | 5213 (~32.6%) | 2027-01-02 UTC |
<!-- STATS_END -->

> **🧬 What is a claim?** A single, testable scientific finding extracted from one paper, paired with its verbatim source quote, evidence strength, and standardized biological entities. Complex findings (such as cohort statistics or multi-factor clinical outcomes) are stored as **claim-only** entries linked to all entities they mention.
>
> **🔗 What is a triple?** A simple `(subject → relationship → object)` link between two biological entities — for example, *NF1* → `GENE_ASSOCIATED_WITH_CONDITION` → *Neurofibromatosis type 1* — attached to an accepted claim when the finding maps cleanly onto a standard Biolink relationship. **Unique triples** counts distinct relationships in the knowledge graph: multiple accepted claims from independent papers can support the same triple, strengthening confidence in that link.
>
> **📄 How is the papers percentage estimated?** A rough denominator of `16,000` total NF1 PubMed articles (`ESTIMATED_NF1_PUBMED_TOTAL` in `scripts/update_stats.py`), derived from a Dec 2026 PubMed query (`16,058` records matching NF1 MeSH/title/abstract; consistent with Hallan et al. 2022, `PMID:35481324`, who found `13,599` Scopus NF1 documents in 2020).

### Assertion stats

<!-- ASSERTION_STATS_START -->
#### Questions Backlog

| 📄 Papers mined | ❓ Total questions | 🟡 Raw | 🟢 Ready | 🔀 Merged | 🗑️ Dropped |
|:---------------:|:------------------:|:------:|:--------:|:---------:|:----------:|
| 4221 | 6929 | 0 | 6841 | 31 | 57 |

> **❓ What is a question?** A specific open scientific question mined from primary paper Discussions/Conclusions (or submitted by researchers) and tracked in [`questions/backlog.jsonl`](questions/backlog.jsonl).
>
> **🟡 Raw:** Newly extracted question awaiting curation, ontology grounding, and deduplication by Otto.
>
> **🟢 Ready:** Curated, grounded to canonical biological CURIEs, and queued for Stan to synthesize into an Assertion.
>
> **🔀 Merged:** Near-duplicate question folded into an existing canonical question (original provenance preserved).
>
> **🗑️ Dropped:** Out-of-scope, unanswerable, or non-NF1 question archived without deletion for full auditability.

#### Assertions & Verdicts

| ✅ Established | 📈 Supported | ⚖️ Conflicting | ❌ Refuted | 🔍 Insufficient (Gaps) | 📊 Accepted | ⏳ Pending | 🚫 Rejected |
|:--------------:|:------------:|:--------------:|:----------:|:----------------------:|:-----------:|:----------:|:-----------:|
| 33 | 137 | 33 | 7 | 919 | 1129 | 0 | 52 |

> **💡 What is an assertion?** An evidence-graded synthesis answering one scientific question by weighing all relevant accepted claims across independent studies — including null and contradictory results — with an explicit scope and verdict.
>
> **✅ Established:** Replicated across genuinely independent studies (`≥ 2`) with no unexplained contrary evidence.
>
> **📈 Supported:** Supported by credible independent evidence (or a single strong scoped study) with explicit limits named.
>
> **⚖️ Conflicting:** Credible evidence on both sides, with disagreement explained by scope, cohort, or design rather than averaged away.
>
> **❌ Refuted:** The weight of independent evidence is against the proposition.
>
> **🔍 Insufficient (Gaps):** Too little or too dependent evidence in the corpus to answer the question — recorded under `assertions/accepted/insufficient/` as a verified NF1 knowledge gap.
<!-- ASSERTION_STATS_END -->

### Graph stats

<!-- GRAPH_STATS_START -->
| 🕸️ Total nodes | 🧪 Biological entities | 🔀 Total edges | 🧭 Typed biological edges | 🔖 Entity links |
|:--------------:|:----------------------:|:--------------:|:-------------------------:|:---------------:|
| 60097 | 11869 | 207151 | 2444 | 162796 |
<!-- GRAPH_STATS_END -->

> **🕸️ What are nodes?** Every vertex in the compiled knowledge graph: all accepted `Claim` nodes, curated `Assertion` nodes, their source `Publication` nodes, and all biological entities.
>
> **🧪 What are entities?** Standardized, CURIE-keyed biological concepts across ontology labels (`Gene`, `Protein`, `Disease`, `Phenotype`, `Drug`, `Pathway`, `CellLine`, `AnimalModel`, `Mutation`, `ClinicalTrial`, and `Dataset`).
>
> **🔀 What are edges?** Every directed relationship in the graph: typed biological edges between entities, entity links from claims to entities, `EXTRACTED_FROM` provenance edges connecting each `Claim` to its source `Publication`, and `CITES_CLAIM` / `SUPERSEDES` edges linking `Assertion` nodes to their underlying claims and superseded versions.
>
> **🧭 What are typed edges?** Biolink semantic relationships directly between two biological entities (e.g., `TREATS`, `INHIBITS`, `HAS_PHENOTYPE`, `GENE_ASSOCIATED_WITH_CONDITION`), coalesced from triple-bearing accepted claims (preserving positive and negative polarity separately) plus curated seed edges.
>
> **🔖 What are links?** `HAS_SUBJECT` and `HAS_OBJECT` connections from every `Claim` node — including claim-only findings that have no direct triple — to all biological entities mentioned in that claim.

![nf1-swarm Biological Entity Network](docs/graph_hairball.png)

*Biological entity network showing typed Biolink triples among genes, proteins, pathways, phenotypes, diseases, and drugs (omitting claim and publication star nodes for clarity). [Explore this knowledge graph interactively in 3D/2D →](https://gwaybio.github.io/nf1-swarm/graph.html)*

![nf1-swarm Knowledge Graph Composition](docs/graph_composition.png)

*Breakdown of compiled knowledge graph nodes by ontology label (left, log scale) and typed biological edges by Biolink predicate (right). Both figures are rebuilt automatically by [scripts/plot_graph_overview.py](scripts/plot_graph_overview.py).*

## The mission: compiling the complete history of NF1

Neurofibromatosis type 1 (NF1; [OMIM #162200](https://omim.org/entry/162200)) is an autosomal dominant genetic disorder affecting ~1 in 3,000 births, caused by loss-of-function variants in *NF1* (encoding neurofibromin, a RAS-GAP tumor suppressor). Its clinical manifestations span skin, nerves, brain, eyes, bone, vasculature, and cognition — from cutaneous and plexiform neurofibromas to optic pathway gliomas and aggressive malignant peripheral nerve sheath tumors (MPNSTs).

Over 85 years of primary NF1 research (~16,000 PubMed articles) remain fragmented across PDFs, tables, and supplements. Static reviews drop cell-type and model context, omit negative results, and lose verbatim provenance. `nf1-swarm` compiles that record into a versioned, evidence-graded knowledge graph where every claim is falsifiable, ontology-grounded, and traceable to an exact source quote.

### Milestone: Full Open-Access Corpus Complete

With the **complete Open-Access (PMC) NF1 literature now processed**, we are running the full **Assertion synthesis wave** across mined scientific questions and expanding into foundational paywalled literature.

![NF1 Literature Compiled Over Time (Cumulative Distribution)](literature/papers_by_year_cdf.png)

*Cumulative publication-year distribution of primary papers compiled so far, spanning more than 85 years of NF1 history (from 1938 to the present).*

![Processed NF1 Literature by Research Field Over Time](literature/papers_by_field_cdf.png)

*Cumulative processed papers stratified by standardized research taxonomy — top: translational domain from [NIH iCite (Hutchins et al., *PLOS Biology* 2019)](https://doi.org/10.1371/journal.pbio.3000416); bottom: primary research subfield from [OpenAlex](https://openalex.org/).*

![Processed NF1 Papers by Publication Era and Access Type](literature/papers_by_access_stacked.png)

*Processed papers broken down by 5-year publication era and access type (Open Access / PMC vs. Paywalled / Non-PMC), updated automatically as the swarm expands from open-access articles into paywalled foundational literature. All three figures are generated by [literature/plots.py](literature/plots.py) and explored in [literature/literature_analysis.ipynb](literature/literature_analysis.ipynb).*

## Why now: made tractable by harnessed agentic AI

Compiling an entire disease's primary literature at quote-level, ontology-grounded resolution has historically been intractable:

- **Manual curation does not scale** across thousands of primary articles, tables, errata, and evolving ontologies.
- **Unharnessed LLMs fail scientific rigor**, hallucinating ontology IDs, conflating background citations with primary results, and dropping negative controls.

**Harnessed agentic AI** makes this tractable by splitting scientific reasoning into narrow specialist roles wrapped in deterministic, human-owned verification boundaries: every output is checked mechanically against formal schemas and external biomedical knowledge bases, and every change is versioned in git under PI oversight.

## What the completed knowledge base unlocks

1. **An auditable NF1 research oracle:** Queryable across genes, proteins, pathways, mutations, cell types, animal models, phenotypes, and drugs — returning exact papers, verbatim quotes, evidence grades, negative results, and documented contradictions.
2. **Translational inference & gap mapping:** Connects molecular mechanisms to clinical outcomes in one standardized graph so researchers and tools can trace cross-scale paths, prioritize candidate therapies, and map verified NF1 knowledge gaps ([GAPMAP, Salem et al., 2025](https://arxiv.org/abs/2510.25055)).

### Watch: The MEK Inhibitor Translational Bridge (1990–2025)

[![Watch: The MEK Inhibitor Translational Bridge in NF1 (1990–2025)](docs/meki_bridge_thumb.png)](https://www.youtube.com/watch?v=XpEkT22cftE)

*35 years of open-access NF1 research traced through the knowledge graph — from 1990 NF1 gene cloning to FDA approval of selumetinib (2020) and mirdametinib (2025). Can this graph reveal existing bridges, or guide the experiments to build new ones?*

## The harnessing system

Scientific trust comes from the harness around the agents, not from trusting any single model output.
`nf1-swarm` enforces rigor across four coupled harnesses: **GitHub**, **claim derivation**, **graph construction**, and **Assertion synthesis**.

![nf1-swarm open-access ingestion and 10-agent curation workflow](docs/workflow_overview.png)

### 1. Harnessing GitHub as the operational backbone

GitHub is not just storage — it is the swarm's execution ledger, concurrency boundary, and governance plane:

- **Durable audit trail:** Every paper moves through a GitHub `[DIRK]` issue where each specialist logs factual `[AgentName] STATUS:` updates. Every commit is attributed to its specialist identity (`.hermes/profiles/<agent>/gitconfig`) and co-authored by the PI, making git history itself an inspectable, portable episodic store ([Git as RAG, 2026](https://arxiv.org/abs/2607.14390)).
- **Collision-free parallel execution:** Agents never edit the shared checkout directly; each task runs in an isolated git worktree (`scripts/new_worktree.sh`) and pushes through a file-locked rebase-and-push helper (`scripts/claim_pipeline_queue.py push-worktree`) paired with atomic file-locked claim-ID counters (`scripts/reserve_claim_id.py`) and PMID-level worker deduplication (`seen_pmids`).
- **Path-scoped governance and automation:** Pre-push hooks (`scripts/refuse_main_push.sh`) block direct pushes to `main` on human-owned rules, schemas, or agent-harness files, enforcing PR review where policy lives while letting validated claims flow directly to `main`. GitHub Actions runs continuous validation, daily stats, scope-drift checks, nightly graphed-issue closing, weekly MCP oracle benchmarks, and Pages deployment.

### 2. Harnessing claim derivation

Claims pass sequentially through a four-stage derivation and verification pipeline:

- **Two-stage FETA extraction (*First Extract, Tag Afterwards*, [Shlyk et al., HeaLing 2026](https://doi.org/10.18653/v1/2026.healing-1.11)):** **Dirk** (Stage 1) reads primary literature and extracts falsifiable claims with verbatim `source_quote` strings, biological context, and initial evidence grades while leaving ontology fields blank. **Otto** (Stage 2) then grounds extracted entities and relationships to canonical identifiers. *Why this is essential:* Shlyk et al. showed that asking an LLM to extract scientific statements and emit ontology IDs simultaneously causes systematic identifier hallucination; decoupling extraction from tagging keeps quotes faithful and turns grounding into verifiable lookup. The overall extract → verify → curate structure also draws on [SciClaims (Ortega & Gómez-Pérez, EMNLP 2025)](https://doi.org/10.18653/v1/2025.emnlp-demos.11).
- **Ontology grounding via [RTX-KG2 (Chamberlain et al., *BMC Bioinformatics* 2023)](https://doi.org/10.1186/s12859-023-05311-2) and standardized vocabularies:** Otto resolves every entity and Biolink predicate against RTX-KG2 (which integrates 73+ biomedical knowledge sources — including [SemMedDB (Kilicoglu & Shin, 2012)](https://doi.org/10.1093/bioinformatics/bts591), [SemRep (Kilicoglu, 2020)](https://doi.org/10.1186/s12859-020-3517-7), UniProt, DrugBank, ChEMBL, OMIM, Reactome, and [HPO (Gargano et al., 2024)](https://doi.org/10.1093/nar/gkad1005)) alongside the SRI Node Normalizer, HGNC, and EBI OLS4. *Why this is essential:* without canonical CURIEs (e.g., `NCBIGene:4763`, `MONDO:0018975`, `HP:0000957`), findings from 1989 and 2023 use incompatible synonyms and cannot join in a single graph or interoperate with external translational graphs. Whenever no Biolink predicate fits cleanly, Otto leaves `semantic_triple: null` rather than forcing an inaccurate edge.
- **Forensic verification and PI curation:** **Archie** independently audits flagged claims against raw tables, figures, supplementary spreadsheets, scanned pages, and PubMed errata — surfacing internal paper contradictions and expressions of concern directly to the human PI while letting verified `SUPPORTED` claims proceed per-claim to Rey. **Rey** performs final curation (`C####+` accepted or `R####+` rejected) only after `claim_validator.py`, `check_cited_pmids.py`, and `check_claim_folders.py` pass with zero failures (CI runs the full `pytest` suite on `main`).

### 3. Deterministic graph construction

- **Property graph ([LadybugDB](https://github.com/LadybugDB/ladybug)):** Accepted claims and curated Assertions are compiled into **14 node types** (`Gene`, `Protein`, `Pathway`, `Mutation`, `Phenotype`, `Disease`, `Drug`, `ClinicalTrial`, `Publication`, `Claim`, `Assertion`, `CellLine`, `AnimalModel`, `Dataset`) and **19 typed Biolink relationship types** plus `CITES_CLAIM` and `SUPERSEDES` provenance edges governed by `scientific-governance/scientific-claim-rules/`. *Why this is essential:* unlike flat tables or embedding-only vector stores, a native property graph supports exact multi-hop mechanistic traversal (e.g., *Drug* → *Pathway* → *Gene* → *CellType* → *Phenotype*) with full claim-level provenance on every edge. **Kim** deterministically builds and verifies the single-file embedded LadybugDB graph (`knowledge-graph/nf1_kg.lbug`, with BM25 full-text search and all 14 verification checks in ~35–40s, zero Docker) via `scripts/build_ladybug.py`. Closing completed `[DIRK]` issues runs nightly at 1:00 AM MST (`08:00 UTC`) in `.github/workflows/daily-health.yml` via `scripts/close_graphed_issues.py` (politely paced at up to 250 issues/night with automatic secondary rate-limit abort).

### 4. Harnessing Assertions

If accepted **Claims** are the genomic *exons* of the NF1 literature (atomic, paper-level facts), **Assertions** are the spliced *transcripts*: curated, question-level scientific answers synthesized across multiple accepted claims. Because cross-paper synthesis has different failure modes than single-paper extraction (cherry-picking, citing unverified claims, fabricating PMIDs, or hiding uncertainty behind arbitrary numeric scores), Assertions run through their own dedicated harness:

- **Dual-channel question intake (`questions/` + `[QUESTION]` issues):** Bulk questions mined from paper Discussions (`H7b`) and constitutive Assertion waves are recorded git-natively as `raw` rows in `questions/backlog.jsonl` (validated against `questions/schema.json`, **zero GitHub API calls** — see [questions/README.md](questions/README.md)), while `[QUESTION]` GitHub issues (`.github/ISSUE_TEMPLATE/question.yml`) stay reserved for human PI, researcher, and `NF1-Craft` player queries.
- **Question QC, ontology grounding & readiness triage (Otto):** Before synthesis, **Otto** curates `raw` backlog rows (`raw → ready / merged / dropped`, zero deletions for full provenance) — grounding `target_entities` to canonical ontology CURIEs, merging near-duplicates while preserving `merged_sources`, de-compounding multi-part questions (`split_from`), and running deterministic corpus-readiness scoring (`scripts/question_queue.py score-readiness`) to populate `corpus_claim_count` and `corpus_pmid_count` ahead of Stan's full `H8` RRF synthesis.
- **Grounded retrieval + adversarial synthesis (Stan, `H8`):** Starting strictly from `claims/accepted/C####+.json` pinned at a `corpus_commit` SHA (never pending, secondary, or rejected claims, and never citing other Assertions as evidence), **Stan** runs a mandatory primary grounded paper-diverse RRF search (`scripts/group_claims.py search`) plus a distinct adversarial `counter_search` looking for contradictory or null findings, then drafts a bounded conclusion, scope, uncertainty summary, and categorical verdict (`established`, `supported`, `conflicting`, `refuted`, or `insufficient` — numeric `confidence_score` fields are forbidden).
- **Deterministic spine + premise audit (`H2`, `H9`):** `scientific-governance/claim-validation-harness/assertion_validator.py` (enforced via pre-commit and CI against PR-only `assertion_contract.yaml` and `assertions/schema.json`) mechanically verifies every cited `claim_id` against the pinned `corpus_commit`, blocks fabricated PMIDs, enforces verdict/study-count rules, and requires both search logs. Whenever a cited claim's underlying quote or numbers are disputed, **Archie** (`H9`) authenticates the premise directly against the raw source paper before synthesis proceeds.
- **Independent PI curation & software-owned IDs (Agnes):** **Agnes** independently audits whether Stan's conclusion follows from the cited claims, checks scope and verdict calibration, and uses `scripts/reserve_assertion_id.py` to accept (`assertions/accepted/<verdict>/A####.json`), reject (`assertions/rejected/AR####.json`), or return the draft to Stan on the same `pending_<8hex>` ID with full `curation_history`. Accepted Assertions are organized into verdict subfolders (`established/`, `supported/`, `conflicting/`, `refuted/`, `insufficient/`) so settled answers and verified NF1 knowledge gaps are separated at a glance.
- **Graph compilation & interactive MCP (`H6`):** `scripts/assertion_graph.py` compiles accepted Assertions into LadybugDB via `(:Assertion)-[:CITES_CLAIM {role, contribution}]->(:Claim)` (never directly to triples, preventing double-counting and supporting claim-only findings) and `(:Assertion)-[:SUPERSEDES]->(:Assertion)` as new papers update earlier verdicts. Batch Assertion waves stay on deterministic CLI tools (`group_claims.py --rev`, `evidence_packet.py`), while `scripts/mcp_oracle.py` exposes 5 read-only Assertion and RRF tools for interactive human and app queries. See [how Assertions are derived](METHODS.md#deriving-assertions).

### 5. How an agent uses the harness

```mermaid
flowchart TD
    subgraph P["In every session's prompt"]
        direction LR
        S["<b>SOUL.md</b><br/>who the agent is, its rules,<br/>which role skill to load"]
        A["<b>AGENTS.md</b><br/>rules every agent shares"]
        I["<b>Skills index</b><br/>name and one line each"]
        M["<b>Memory</b><br/>per profile, not in git"]
    end
    subgraph D["Loaded when the task needs it"]
        direction LR
        R["<b>Role skill</b> and references<br/>the procedure; locked,<br/>changed by PR"]
        G["<b>Agent skills</b><br/>what this agent learned;<br/>it writes them"]
    end
    subgraph E["Outside the prompt, enforced by tools"]
        direction LR
        C["<b>config.yaml</b><br/>model, skill folders, and the<br/>working directory that finds AGENTS.md"]
        H["<b>gitconfig and git hooks</b><br/>identity, trailer, push guard"]
        V["<b>Validator and governance specs</b><br/>what a valid claim is"]
    end
    S -->|names| R
    I -->|lists| R
    I -->|lists| G
    R -->|says to run| V
```

- **In the prompt of every session:** the soul (identity and the agent's own rules), `AGENTS.md` (shared rules, found through the working directory set in `config.yaml`), a one-line index of the agent's skills, and the agent's local memory.
- **Loaded when needed:** the agent loads a skill's full procedure only when its soul or index points to it; role skills are locked and changed only by PR, while agent skills capture learned lessons.
- **Outside the prompt:** gitconfig, commit/push hooks, and the governance validator enforce identity, provenance, and schema rules regardless of what an agent remembers (`scripts/check_profiles.py` and `tests/test_harness_integrity.py` verify profile alignment, skill frontmatter, and reference links across Hermes and Antigravity, while `scripts/workflows/eval_harness.py` runs A/B behavioral evals on harness PRs). On every push to `main`, `.github/workflows/ci.yml` independently runs claim validation, harness & unit tests, and a zero-Docker full-corpus LadybugDB build+check (`scripts/build_ladybug.py --check`), while `.github/workflows/daily-health.yml` validates graph health nightly and politely closes graphed `[DIRK]` issues (`scripts/close_graphed_issues.py`).

## The team

| Agent | Role |
|-------|------|
| **Graude** | Orchestrator — owns GitHub issues as task board, routes work, tracks pipeline state |
| **Dirk** | Reads primary literature, extracts falsifiable claims with verbatim quotes (FETA Stage 1) |
| **Otto** | Grounds extracted entities and triples to canonical CURIEs via RTX-KG2 and ontologies (FETA Stage 2); curates `questions/backlog.jsonl` (`raw → ready / merged / dropped`, CURIE grounding, dedup, and corpus-readiness triage) |
| **Archie** | Independently fact-checks flagged claims against raw tables, figures, scans, and errata (SUPPORTED / CONTRADICTED / BLOCKED) |
| **Stan** | Answers scientific questions from accepted claims as Assertions, with a scope and a verdict |
| **Kim** | Deterministically builds and verifies the LadybugDB knowledge graph (`scripts/build_ladybug.py`) |
| **Rey** | PI/senior curator — final accept/reject curation (`C####+` / `R####+`) and schema rulings |
| **Agnes** | Curator of Assertions — independently audits Stan's conclusions, scope, study counts, and verdicts (`A####` / `AR####` / return) |
| **Emily** | Scientific infrastructure engineer — validator, claim tooling, grounding/fetch code, seeds, databases |
| **Milo** | GitHub and agentic-harness engineer (DevOps) — workflows, hooks, README stats automation, harness PRs, git-first retrieval |

All bot commits are co-authored by Gregory Way (PI).
Graude coordinates the team across **Hermes** (`message_agent` single-agent routing) and **Antigravity** (`scripts/workflows/claim_pipeline.py` parallel waves and `/swarm`), both converging on the same git history and GitHub issue audit trail.

## Corpus health and scope drift

![nf1-swarm 100-Paper Scope Drift Health Check](docs/scope_drift.png)

Because `nf1-swarm` autonomously queues cited primary papers, an unchecked citation graph could gradually drift two hops away from germline NF1 into sporadic pan-cancer cohorts or unrelated topics.
Rather than applying brittle drop-filters that risk false negatives on landmark NF1 papers with non-obvious titles, we track scope drift quantitatively per 100-paper wave using PubMed MeSH headings, titles, abstracts, and keywords (`scripts/plot_scope_drift.py`, regenerated daily).
Core NF1 covers germline NF1 in humans, germline NF1-overlap RASopathies and differential diagnosis (e.g., Legius syndrome / *SPRED1*, NF1-Noonan overlap, Watson syndrome), neurofibromin biology/signaling, and *NF1* model systems (mouse, *Drosophila*, yeast *IRA1*/*IRA2*, etc.).
Keeping the drift curve flat well below the **15% threshold** confirms the swarm stays on mission, and any spike at or above 15% triggers a human-led review of flagged open issues.

## Evidence strength scale

Every claim carries an `evidence_strength` (1–5) and `evidence_type`.
These are assigned by Dirk at extraction and may be revised by Rey at curation.

| Strength | Label | Meaning | Allowed evidence types |
|----------|-------|---------|----------------------|
| **5** | Definitive | Two or more independent studies showing the same result (independent replication), or foundational biochemical proof accepted as scientific consensus. Strength 5 depends on replication, not on evidence type | `ECO:0000180`, `ECO:0000181`, `ECO:0000179`, `ECO:0000178` |
| **4** | Strong | Single well-powered clinical study, multiple independent cohort studies, or replicated preclinical studies in validated models | `ECO:0000180`, `ECO:0000181`, `ECO:0000179` |
| **3** | Moderate | Preclinical evidence in validated NF1 models, small but well-designed clinical studies, or cross-validated computational predictions. Also: any claim extracted from abstract-only (no full text) is capped at 3 regardless of underlying evidence | `ECO:0000179`, `ECO:0000178`, `ECO:0000181`, `ECO:0000180`, `ECO:0007672`, `ECO:0000044` |
| **2** | Preliminary | Single small study, case reports, early-phase clinical observations, or unvalidated computational predictions | `ECO:0000180`, `ECO:0000178`, `ECO:0000181`, `ECO:0007672`, `ECO:0000044`, `ECO:0000034`, `ECO:0000033` |
| **1** | Speculative | Expert opinion, theoretical framework, or hypothesis not yet tested experimentally | `ECO:0000034`, `ECO:0000033`, `ECO:0007672`, `ECO:0000044` |

**On evidence types:** `evidence_type` is one of eight terms from the Evidence and Conclusion Ontology (ECO), listed with their labels in `claim_contract.yaml` (`evidence_types`).
`ECO:0000178` is living cells, including cultured cells and yeast; `ECO:0000181` is a cell-free assay on purified components, such as the direct GTP hydrolysis measurement in Xu et al. 1990.
`ECO:0000033` goes on a secondary claim only, and a secondary claim cannot be accepted.
The rubric is guidance (`evidence_rubric.yaml`, version 2.0): a strength and type pairing that breaks it is reported as a WARN.

**On convergent evidence:** A shared relationship is a lead, not a replication count. Stan explains how observations fit together, and does not assign a numerical confidence_score or change `evidence_strength`.

## Biological context fields

Claims carry optional biological context that scopes where the evidence was obtained.
Each field holds the text as the paper gives it (Dirk, at extraction), and a standard identifier where one exists (Otto, at grounding). One context per claim (`DESIGN.md` A5).

| Field | Text | Standard identifier |
|-------|------|---------------------|
| Organism | `organism` | NCBI Taxonomy (`organism_id`, e.g. `NCBITaxon:9606`) |
| Cell line | `cell_line` | Cellosaurus (`cell_line_id`, `CVCL_...`) |
| Cell type | `cell_type`, e.g. "Schwann cell" | Cell Ontology (`cell_type_id`, e.g. `CL:0002573`) |
| Tissue | `tissue`, e.g. "peripheral nerve" | UBERON (`tissue_id`, e.g. `UBERON:0001021`) |
| Genotype (animal models) | `genotype` | MGI allele accession (`genotype_id`) |
| Construct | `construct` | none (bespoke engineered plasmids, truncations, and shRNAs have no universal ontology) |
| Assay | `assay` | optional OBI identifier (`assay_id`) |
| Variant | `variant.text`, `variant.reference_sequence` (as written) | HGVS normalized by Otto on GRCh38 / MANE Select (`genomic_hgvs`: `NC_000017.11`, `mane_c_hgvs`: `NM_001042492.3`, `mane_p_hgvs`: `NP_001035957.1`) |

These fields are optional — not all claims have cell-type or tissue specificity.
When present, they make the graph queryable by biological context: "which claims about NF1 were demonstrated specifically in Schwann cells?" or "which drug response claims come from human tissue vs. mouse models?"

NF1's phenotypic diversity is partly explained by cell-type-specific effects of neurofibromin loss.
A claim true in Schwann cells may not hold in astrocytes.
These fields make that distinction computable.

## Testing philosophy

This project adopts two principles for agentic codebases:

1. **Tests as data** (Vaccari, 2026): Acceptance tests live as tables and YAML files, not code.
   Agents write rows into test tables — they never modify the harness.
   `scientific-governance/claim-validation-harness/` is human-owned and CODEOWNERS-protected.

2. **Specification-first verification** (AlphaProof Code, DeepMind, 2026): Humans write the specifications (`scientific-governance/scientific-claim-rules/`).
   Agents prove compliance.
   A claim failing the validator is rejected regardless of who wrote it.

## Pull requests and direct pushes

Changes fall into three categories (details in `AGENTS.md`, "Pull requests"):

1. **Agent harness** needs a PR: `AGENTS.md`, `.agents/` (Antigravity rules and skill bridge), and `.hermes/` (souls, skills, profile files).
2. **Scientific governance** needs a PR: `scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`, `assertions/schema.json`, `benchmarks/mcp-oracle/questions/approved/`, `DESIGN.md`, `.github/CODEOWNERS`.
   These define what a correct claim, assertion, benchmark, and graph are.
3. **Everything else** is pushed directly to `main`.

A pre-push hook refuses a direct push to `main` that touches categories 1 or 2.
Gregory dispatches review of every PR.

## Querying the Graph (MCP Oracle)

`scripts/mcp_oracle.py` exposes the compiled NF1 knowledge graph as a read-only **Model Context Protocol (MCP)** server so any MCP client (Claude Desktop, Antigravity, Cursor, or Hermes) can ask natural-language NF1 questions backed by exact `claim_id`s, PMIDs, evidence grades, and verbatim `source_quote`s. It queries the local single-file LadybugDB `.lbug` database directly (zero daemon, zero Docker, zero passwords).

### 0. Clone the repository (requires [uv](https://docs.astral.sh/uv/) & Python 3.11+)

```bash
git clone https://github.com/gwaybio/nf1-swarm.git
cd nf1-swarm
```

### 1. Build the local `.lbug` graph (prerequisite)

```bash
# Build knowledge-graph/nf1_kg.lbug with BM25 full-text search (~35–40s, zero Docker)
# (Or download a prebuilt nf1_kg.lbug release artifact once published)
uv run python scripts/build_ladybug.py --fts

# Optional: run the read-only MCP oracle server directly over stdio
uv run --extra mcp python scripts/mcp_oracle.py
```

### 2. Connect an MCP client

Merge the `nf1-swarm-oracle` entry below into your client's `"mcpServers"` object (replace `/path/to/nf1-swarm` with your local clone path):

```json
{
  "mcpServers": {
    "nf1-swarm-oracle": {
      "command": "uv",
      "args": ["run", "--project", "/path/to/nf1-swarm", "--extra", "mcp", "python", "scripts/mcp_oracle.py"]
    }
  }
}
```

- **Claude Desktop:** Edit your config file — macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`; Windows: `%APPDATA%\Claude\claude_desktop_config.json`; Linux: `~/.config/Claude/claude_desktop_config.json` — merge the `"mcpServers"` block above, then fully quit and restart Claude Desktop. Click the **Search & Tools** (hammer/sliders) icon in a new chat to confirm all 11 `nf1-swarm-oracle` tools are listed.
- **Cursor / Antigravity:** Paste the same `"mcpServers"` block into `~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (project-local) for Cursor, or into Antigravity's MCP server configuration (`mcp_config.json`), then reload MCP servers.
- **Quick test prompt:** After restarting your client, paste: *"Using the nf1-swarm oracle, what evidence links selumetinib to plexiform neurofibroma, including adverse events as of 2020 vs. today? Cite claim IDs, PMIDs, and verbatim quotes."*

| Tool | Purpose |
|------|---------|
| `resolve_entity(query, label?, limit?)` | Map free-text names, NF1 abbreviations (`pNF`, `MPNST`, `ERK`), or CURIEs to canonical graph entities |
| `search_claims(query, entity_curies?, min_strength?, as_of_year?, limit?)` | BM25 full-text search over accepted claims with entity, strength, and temporal filters + verbatim quotes |
| `search_claims_rrf(query, limit?)` | Grounded paper-diverse Reciprocal Rank Fusion (H8) search over accepted claims with CURIE matching |
| `get_entity_neighborhood(curie, as_of_year?, limit?)` | Return typed Biolink summary edges + linked claims and `reinforced_by`/`contradicted_by` provenance |
| `find_paths(source_curie, target_curie, max_hops?, limit?)` | Bounded multi-hop biological paths (`1–4` hops) with supporting `claim_id`s per hop |
| `list_assertions(verdict?, limit?)` | List curated Assertions (`A####`) in the compiled graph, optionally filtered by categorical verdict |
| `get_assertion(assertion_id)` | Return full Assertion details, cited `Claim` provenance (`CITES_CLAIM`), and `SUPERSEDES` lineage |
| `get_assertions_for_entity(curie, limit?)` | Find curated Assertions whose cited claims reference a canonical entity CURIE |
| `get_dependent_assertions(claim_id)` | Identify every Assertion citing a given `Claim` (for re-evaluation when a claim changes) |
| `get_schema()` | Dynamic governance node labels, Biolink edge types, `Claim`/`Assertion` properties, and live graph counts |
| `run_cypher_readonly(query, limit?)` | Strictly read-only Cypher escape hatch (rejects all write/DDL clauses) with a row cap |

## Quick start

```bash
# 1. Install dependencies (Python 3.11+, uv required)
uv sync

# 2. Install git hooks (enforces co-author trailer on bot commits)
uv run pre-commit install

# 3. Build and verify the embedded LadybugDB graph (~35–40s, zero Docker)
uv run python scripts/build_ladybug.py --fts
uv run python scripts/build_ladybug.py --check

# 4. Run claim validation and unit tests
uv run python scientific-governance/claim-validation-harness/claim_validator.py
uv run --extra dev pytest
```

> **Always use `uv run python`** — never bare `python3`. The project venv at `.venv/` has all required packages.
>
> **Helpful local CLI tools (for running swarm agents):** Alongside `git`, `uv`, and `gh`, install `ripgrep` (`rg`), `jq`, `poppler-utils` (`pdftotext`/`pdftoppm`), and `tesseract-ocr` (`tesseract`) — e.g. `sudo apt install ripgrep jq poppler-utils tesseract-ocr` or `brew install ripgrep jq poppler tesseract` — to avoid shell fallback turns and support local PDF extraction/OCR.

## Repository structure

```
nf1-swarm/
├── AGENTS.md                    # Shared rules across all agents (worktrees, identity, PR categories)
├── DESIGN.md                    # Architecture, node/edge schema, design decisions
├── METHODS.md                   # FETA extraction, RTX-KG2 grounding, and Assertion derivation methodology
├── CITATION.cff                 # Full reference list for all methods used
│
├── assertions/
│   ├── pending/                 # Draft Assertions awaiting Agnes curation (Stan deposits pending_<hex>.json)
│   ├── accepted/                # Agnes-accepted Assertions organized by verdict subfolder (<verdict>/A####.json):
│   │   ├── established/         # Replicated across independent studies, no unexplained contrary evidence
│   │   ├── supported/           # Credible evidence with explicit scope limits
│   │   ├── conflicting/         # Credible evidence on both sides, disagreement explained
│   │   ├── refuted/             # Weight of evidence is against the proposition
│   │   └── insufficient/        # Verified NF1 knowledge gaps (honest insufficient-evidence findings)
│   ├── rejected/                # Agnes-rejected Assertions (AR####.json), preserved for auditability
│   └── schema.json              # JSON Schema for all Assertions (PR-only)
│
├── questions/
│   ├── README.md                # Durable NF1 Open Questions resource, Otto QC lifecycle & score-readiness guide
│   ├── backlog.jsonl            # Git-native queue of Discussion-mined (H7b) & wave questions (0 GitHub API calls)
│   ├── mined_papers.csv         # Provenance ledger of papers checked for Discussion-mined questions
│   ├── dirk_reread_queue.csv    # Targeted re-read queue for Dirk
│   └── schema.json              # JSON Schema for question intake
│
├── claims/
│   ├── pending/                 # Primary claims awaiting curation (Dirk deposits, Otto grounds, Rey curates)
│   ├── secondary/               # Review-sourced secondary leads (excluded from graph & README stats)
│   ├── accepted/                # Rey-accepted claims; the graph is built from these and the seeds
│   ├── rejected/                # Rey-rejected claims (R####+), preserved for auditability & resurrection
│   ├── provenance.csv           # Generated claim-to-paper provenance index
│   └── schema.json              # JSON Schema for all claims
│
├── literature/
│   ├── processed.md             # Papers completed with claim IDs
│   ├── plots.py                 # Reusable corpus plotting functions (auto-run by update-stats.yml)
│   ├── paper_access.csv         # Cached NCBI PMC access status (open_access vs paywalled) per processed PMID
│   ├── paper_fields.csv         # Cached NIH iCite domain & OpenAlex subfield per processed PMID
│   ├── authors.jsonl            # OpenAlex author profiles for NF1 papers (synced weekly)
│   ├── paper_authors.jsonl      # Paper-to-author authorship index
│   ├── institutions.jsonl       # OpenAlex institutional affiliations for NF1 papers
│   ├── literature_analysis.ipynb # Interactive notebook importing literature/plots.py for corpus figures
│   ├── papers_by_year_cdf.png   # Cumulative distribution of processed NF1 papers by publication year
│   ├── papers_by_field_cdf.png  # Two-panel CDF by NIH iCite domain and OpenAlex primary subfield
│   ├── papers_by_access_stacked.png # Stacked OA vs paywalled processed papers by 5-year era
│   ├── fetcher.py               # PubMed / PMC / bioRxiv fetcher
│   ├── extractor.py             # FETA Stage 1 heuristic pre-filter
│   └── rtx_kg2.py               # RTX-KG2 TRAPI client for Otto
│
├── knowledge-graph/
│   ├── seeds/                   # Bootstrap Cypher (core NF1 biology, phenotypes, treatments) + entity_names.csv
│   └── queries/                 # Example read Cypher queries
│
├── site/                        # Static GitHub Pages templates & interactive 3D/2D graph explorer (built by build_pages.py)
├── shorts/                      # Evidence-first YouTube Shorts studio (`nf1-short` CLI, renderer, and 2-layer validator)
│
├── logs/                        # Reproducible operational run logs
│   └── claim_pipeline_runs_log.jsonl # Append-only JSONL log of batch pipeline runs
│
├── scripts/
│   ├── assertion_graph.py       # Deterministic Assertion -> LadybugDB compiler (CITES_CLAIM / SUPERSEDES)
│   ├── build_ladybug.py         # Zero-Docker embedded LadybugDB graph builder + 14 verification checks
│   ├── build_graph.py           # Pure deterministic graph build-plan library (accepted claims + seeds)
│   ├── build_pages.py           # Static GitHub Pages builder driven by README.md
│   ├── claim_pipeline_queue.py  # GitHub issue queue selection, union dedup, and file-locked push helper
│   ├── close_graphed_issues.py  # Politely close graphed [DIRK] issues (run nightly by daily-health.yml)
│   ├── mcp_oracle.py            # Read-only MCP oracle server over LadybugDB (11 tools)
│   ├── plot_graph_overview.py   # Knowledge graph hairball & composition figure generator
│   ├── question_queue.py        # Git-native question backlog & [QUESTION] intake helper (H7b)
│   ├── reserve_assertion_id.py  # Atomic file-locked A#### / AR#### Assertion ID allocator and lifecycle helper
│   ├── reserve_claim_id.py      # Atomic file-locked C#### / R#### claim ID allocator and lifecycle helper
│   ├── update_stats.py          # README live KPI stats & provenance.csv generator
│   ├── plot_scope_drift.py      # PubMed-MeSH 100-paper scope drift health-check figure generator
│   ├── workflows/               # Antigravity pipeline (claim_pipeline.py), PR review (review_pr.py), & harness eval (eval_harness.py)
│   ├── verify_paper.py          # Pre-flight PMID/DOI verification
│   ├── new_worktree.sh          # Per-agent isolated worktree & git-identity setup
│   ├── enforce_coauthor.sh      # commit-msg hook — blocks bot commits missing co-author trailer
│   └── refuse_main_push.sh      # pre-push hook — enforces PRs on agent-harness & governance paths
│
├── benchmarks/                  # Weekly MCP oracle retrieval & parity benchmark suite (benchmarks/mcp-oracle/)
├── experiments/                 # Controlled agentic evaluation experiments (e.g. model-tier-stability/)
├── tests/                       # Pytest unit & integration suite (validators, pipeline, graph builders, oracle, harness)
│
├── scientific-governance/
│   ├── scientific-claim-rules/  # TRUSTED: human-written scientific contract (PR)
│   ├── claim-validation-harness/ # governance (PR): the validator and its tests
│   ├── required-graph-assertions/ # Agent-writable test data tables
│   └── approved-graph-snapshots/  # Approval snapshots of known-good graph state
│
├── .agents/                     # Antigravity persona & skill bridge to .hermes/
│
└── .hermes/
    ├── agentic_harness/skills/  # role_skills/<role>/ and agent_skills/<agent>/
    └── profiles/                # Agent identity files (SOUL.md, profile.yaml, gitconfig)
```

## References

See [CITATION.cff](CITATION.cff) and [METHODS.md](METHODS.md) for the complete reference list covering FETA extraction, SciClaims, SemRep/SemMedDB, RTX-KG2, GAPMAP, HPO, publication-bias scoring (Ioannidis, Bartoš, Langan), MemGPT, DACS, and Git as RAG.
