# nf1-swarm

An agentic AI swarm compiling the known history of NF1 (Neurofibromatosis type 1) biology and clinical outcomes into a structured, traversable knowledge graph.

<!-- STATS_START -->
| 🧬 Accepted claims | 🔗 Unique triples | ⏳ Pending claims | 📄 Papers processed | 🕐 Updated |
|:-----------------:|:-----------------:|:-----------------:|:-------------------:|:----------:|
| 7173 | 440 | 596 | 482 | 2026-12-13 UTC |
<!-- STATS_END -->

> **What is a claim?** A single, testable scientific finding extracted from one paper, paired with its verbatim source quote, evidence strength, and standardized biological entities. Complex findings (such as cohort statistics or multi-factor clinical outcomes) are stored as **claim-only** entries linked to all entities they mention.
>
> **What is a triple?** A simple `(subject → relationship → object)` link between two biological entities — for example, *NF1* → `GENE_ASSOCIATED_WITH_CONDITION` → *Neurofibromatosis type 1* — attached to an accepted claim when the finding maps cleanly onto a standard Biolink relationship. **Unique triples** counts distinct relationships in the knowledge graph: multiple accepted claims from independent papers can support the same triple, strengthening confidence in that link.

## What this is

NF1 is a rare genetic disease (OMIM #162200) caused by loss-of-function mutations in the *NF1* gene encoding neurofibromin, a RAS-GTPase activating protein.
It is one of the most common single-gene disorders affecting the nervous system (1:3000 births), with broad phenotypic expression spanning skin, nervous system, eyes, bones, vasculature, and cognition.

This repository is the working home of an AI agent swarm that reads primary literature, extracts structured claims, grounds them to canonical ontology identifiers, verifies them against raw data, curates them through PI-level review, and deposits them into a Neo4j knowledge graph.
All work is auditable, versioned, and traceable to source via git history.

## The team

| Agent | Role |
|-------|------|
| **Graude** | Orchestrator — owns GitHub issues as task board, routes work, tracks pipeline state |
| **Dirk** | Reads primary literature, extracts falsifiable claims (FETA Stage 1) |
| **Otto** | Grounds extracted entities to canonical CURIEs via RTX-KG2 (FETA Stage 2) |
| **Archie** | Fact-checks claims against raw data; returns SUPPORTED / CONTRADICTED / INCONCLUSIVE |
| **Stan** | Statistician — publication bias analysis, confidence scoring (PET-PEESE / RoBMA-PSMA) |
| **Kim** | Builds and traverses the Neo4j knowledge graph |
| **Rey** | PI/senior curator — final accept/reject decisions on all claims |
| **Emily** | Scientific infrastructure engineer — validator and claim tooling, grounding and fetch code, seeds, databases |
| **Milo** | GitHub and agentic-harness engineer (DevOps) — workflows, hooks, nightly stats, harness PRs; also episodic store, DACS registry, retrieval |

All bot commits are co-authored by Gregory Way (PI).
Each agent's git identity is in `.hermes/profiles/<agent>/gitconfig`.

## Claim pipeline

Claims flow through a strict per-claim lifecycle while papers and claims move concurrently across the team.

![nf1-swarm architecture](docs/architecture.png)

**Dirk** extracts falsifiable claims with verbatim quotes (Stage 1), **Otto** grounds entities to canonical Biolink/RTX-KG2 CURIEs (Stage 2), **Archie** runs independent source fact-checks when flagged, **Rey** performs PI-level curation (`C####+` accepted or `R####+` rejected), **Kim** deterministically rebuilds the Neo4j graph from accepted claims (`scripts/build_graph.py`), and **Stan** scores confidence and publication bias as replications accumulate.

## Corpus health and scope drift

![nf1-swarm 100-Paper Scope Drift Health Check](docs/scope_drift.png)

Because `nf1-swarm` autonomously queues cited primary papers, an unchecked citation graph could gradually drift two hops away from germline NF1 into sporadic pan-cancer cohorts or unrelated topics.
Rather than applying brittle drop-filters that risk false negatives on landmark NF1 papers with non-obvious titles, we track scope drift quantitatively per 100-paper wave using PubMed MeSH headings, titles, abstracts, and keywords (`scripts/plot_scope_drift.py`, regenerated daily).
Core NF1 covers germline NF1 in humans, germline NF1-overlap RASopathies and differential diagnosis (e.g., Legius syndrome / *SPRED1*, NF1-Noonan overlap, Watson syndrome), neurofibromin biology/signaling, and *NF1* model systems (mouse, *Drosophila*, yeast *IRA1*/*IRA2*, etc.).
Keeping the drift curve flat well below the **15% threshold** confirms the swarm stays on mission, and any spike at or above 15% triggers a human-led review of flagged open issues.

## Communication model

- **GitHub issues** — shared, human-readable durable audit trail for Gregory. Every stage posts factual `[AgentName] STATUS:` updates; no agent-to-agent routing or tagging happens in comments.
- **Tandem orchestration (Hermes & Antigravity)** — Graude coordinates agents through **Hermes** (`message_agent`, single-agent routing with no direct peer DMs) and **Antigravity** (`scripts/workflows/claim_pipeline.py` batch waves and `/swarm`), both converging on the same git history and GitHub issue trail.

## How an agent uses the harness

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

- **In the prompt of every session:** the soul (identity and the agent's own rules), `AGENTS.md` (shared rules, found through the working directory set in `config.yaml`), a one-line index of the agent's skills, and the agent's memory.
  Memory belongs to one profile and is not in git.
- **Loaded when needed:** the agent reads a skill's full text only when the index or its soul points to it.
  The role skill is the procedure and is changed by PR; agent skills are the agent's own lessons.
- **Outside the prompt:** `config.yaml` and `gitconfig` configure Hermes and git; hooks and the validator enforce the rules whether or not an agent remembers them.
  `scripts/check_profiles.py` checks that the live profiles still match what is tracked here.

## Quick start

```bash
# 1. Install dependencies (Python 3.11+, uv required)
uv sync

# 2. Install git hooks (enforces co-author trailer on bot commits)
uv run pre-commit install

# 3. Start Neo4j (bolt://localhost:7687, credentials: neo4j/<see secrets>)
sudo systemctl start neo4j

# 4. Bootstrap a scratch graph: the schema files, then scripts/build_graph.py --apply (not on the live port 7687).
#    NEO4J_URI and NEO4J_PASSWORD come from the environment and have no default.
NEO4J_URI=bolt://localhost:7688 uv run python knowledge_graph/seeds/bootstrap.py

# 5. Run the test harness
uv run python scientific-governance/claim-validation-harness/claim_validator.py
NEO4J_URI=bolt://localhost:7688 NEO4J_PASSWORD=... uv run python scientific-governance/claim-validation-harness/approval_checker.py
```

> **Always use `uv run python`** — never bare `python3`. The project venv at `.venv/` has all required packages.

## Repository structure

```
nf1-swarm/
├── AGENTS.md                    # Agent roles, pipeline protocol, communication rules
├── DESIGN.md                    # Architecture, node/edge schema, design decisions
├── METHODS.md                   # FETA extraction, RTX-KG2, publication bias methodology
├── CITATION.cff                 # Full reference list for all methods used
│
├── claims/
│   ├── pending/                 # Claims awaiting curation (Dirk deposits, Otto grounds, Rey curates)
│   ├── accepted/                # Rey-accepted claims; the graph is built from these and the seeds
│   ├── rejected/                # Rey-rejected claims (R####+), preserved for auditability & resurrection
│   ├── provenance.csv           # Generated claim-to-paper provenance index
│   └── schema.json              # JSON Schema for all claims
│
├── literature/
│   ├── queue.md                 # Papers assigned to Dirk (PENDING / IN_PROGRESS / DONE)
│   ├── processed.md             # Papers completed with claim IDs
│   ├── fetcher.py               # PubMed / PMC / bioRxiv fetcher
│   ├── extractor.py             # FETA Stage 1 heuristic pre-filter
│   └── rtx_kg2.py               # RTX-KG2 TRAPI client for Otto
│
├── knowledge_graph/
│   ├── seeds/                   # Bootstrap Cypher (core NF1 biology, phenotypes, treatments)
│   ├── migrations/              # Frozen historical migrations 001–013 (superseded by build_graph.py)
│   ├── queries/                 # Read queries + reserve_claim_id.py
│   └── schema/                  # Constraints and indexes
│
├── swarm_memory/                # Milo's shared episodic memory store
│   ├── registry.md              # DACS ≤200-token status per agent
│   ├── episodes/                # Completed work-phase summaries
│   └── nightly_stats.py         # Nightly status files (02:00 UTC, Milo)
│
├── scripts/
│   ├── build_graph.py           # Deterministic full-graph rebuild from accepted claims + seeds
│   ├── claim_pipeline_queue.py  # Queue selection, union deduplication, and serialized push helper
│   ├── plot_scope_drift.py      # PubMed-MeSH 100-paper scope drift health-check figure generator
│   ├── workflows/               # Antigravity batch pipeline (claim_pipeline.py) & PR review (review_pr.py)
│   ├── verify_paper.py          # Pre-flight PMID/DOI verification (Graude uses before assigning)
│   ├── enforce_coauthor.sh      # commit-msg hook — blocks bot commits missing co-author trailer
│   ├── backup_graph.sh          # Neo4j dump (7-day retention)
│   └── restore_graph.sh         # Neo4j restore from dump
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

## Knowledge graph

Neo4j Community Edition, `bolt://localhost:7687`.
Schema spans 13 node types and 20+ relationship types: Gene, Protein, Pathway, Mutation, Phenotype, Disease, Drug, ClinicalTrial, Publication, Claim, CellLine, AnimalModel, Dataset.

RTX-KG2 (73+ integrated biomedical sources) is the external knowledge oracle for entity grounding and edge existence checks.
See `METHODS.md` for full methodology.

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
2. **Scientific governance** needs a PR: `scientific-governance/scientific-claim-rules/`, `scientific-governance/claim-validation-harness/`, `scientific-governance/approved-graph-snapshots/`, `claims/schema.json`, `DESIGN.md`, `.github/CODEOWNERS`.
   These define what a correct claim and graph are.
3. **Everything else** is pushed directly to `main`.

A pre-push hook refuses a direct push to `main` that touches categories 1 or 2.
Gregory dispatches review of every PR.

## References

See `CITATION.cff` for the full reference list covering FETA extraction, RTX-KG2, publication bias methodology, MemGPT, DACS, and all other methods implemented in this project.

---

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

**On convergent evidence:** `evidence_strength` reflects a single paper.
As more supporting papers accumulate in `supporting_dois`, Stan computes a `confidence_score` (0–1) adjusted for publication bias, correlated evidence, and independence.
A claim at strength 3 with five independent replications may carry a higher confidence_score than a strength 4 claim with a single study.

## Biological context fields

Claims carry optional biological context that scopes where the evidence was obtained.
Each field holds the text as the paper gives it (Dirk, at extraction), and a standard identifier where one exists (Otto, at grounding). One context per claim (DESIGN.md A5).

| Field | Text | Standard identifier |
|-------|------|---------------------|
| Organism | `organism` | NCBI Taxonomy (`organism_id`, e.g. `NCBITaxon:9606`) |
| Cell line | `cell_line` | Cellosaurus (`cell_line_id`, `CVCL_...`) |
| Cell type | `cell_type`, e.g. "Schwann cell" | Cell Ontology (`cell_type_id`, e.g. `CL:0002573`) |
| Tissue | `tissue`, e.g. "peripheral nerve" | UBERON (`tissue_id`, e.g. `UBERON:0001021`) |
| Genotype (animal models) | `genotype` | MGI allele accession (`genotype_id`) |
| Construct | `construct` | none |
| Assay | `assay` | optional OBI identifier (`assay_id`) |
| Variant | `variant` object: the text as written, reference sequence, HGVS normalized by Otto | none |

These fields are optional — not all claims have cell-type or tissue specificity.
When present, they make the graph queryable by biological context: "which claims about NF1 were demonstrated specifically in Schwann cells?" or "which drug response claims come from human tissue vs. mouse models?"

NF1's phenotypic diversity is partly explained by cell-type-specific effects of neurofibromin loss.
A claim true in Schwann cells may not hold in astrocytes.
These fields make that distinction computable.
