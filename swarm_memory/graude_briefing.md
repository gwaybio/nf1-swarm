# Graude Session Briefing
Generated: 2026-12-09 14:16 UTC  |  Load this file first. Do not call gh issue list.

## Main CI
  main CI green
  last runs: 4735fd9=success  16b5025=cancelled  6b400a7=cancelled  1d0f107=cancelled  141be5c=success

## Pipeline
  accepted: 24  pending: 168  rejected: 37
  papers queued: 57  blocked (paywalled): 5

## Recent commits
  e9224a3 chore(stats): update swarm progress 2026-12-08
  4735fd9 ontology(otto): ground pending_5eb3883d, drop human HRAS from pending_0080c706 (issue 186)
  16b5025 ontology(graude): tissue_id for pending_f99fb113 is hippocampal formation, not Ammon's horn (issue 186)

## Open issues
  # 69 [graude] 18d  [EMILY] Contract pre-flight validation script for claim extractio
  # 75 [graude] 17d  [DESIGN] Dual-encoding graph schema: typed edges + reified Claim 
  # 77 [emily] 11d  [DESIGN] Rename testing/ -> scientific-governance/ with descripti
  # 80 [emily] 11d  [EMILY] Semantic validation layer: SRI Node Normalizer check at K
  # 81 [milo ] 11d  [MILO] CI: validate only changed claims on each push (not full sc
  # 82 [emily] 11d  [EMILY] Provenance integrity check: Neo4j graph vs claims/accepte
  # 84 [emily] 11d  [EMILY] Fix seed file: Plexiform neurofibroma should be Disease n
  # 85 [emily] 11d  [EMILY] KIM_GUIDE.md: edge_type in related_nodes must use valid v
  # 94 [graude] 10d  [ENGINEERING] CodeRabbit completion signal: detect paused/skipped
  #132 [rey  ] 10d  [DESIGN] Secondary-source claims as leads: source_tier, cited PMI
  #135 [rey  ]  9d  [REY][EMILY] Build option B: source_tier and cited_pmids for seco
  #137 [rey  ]  9d  [DESIGN] Outcome, safety and null-result claims have no graph rep
  #138 [otto ]  9d  [OTTO][EMILY] C0031/C0032 object is a Gene but ACTIVATES needs a 
  #159 [rey  ]  8d  [DESIGN] Time in the graph: ClaimEvent not built, source_date mos
  #162 [milo ]  7d  [DESIGN] Revisit main-push guards: path-scoped instead of a blank
  #163 [graude]  7d  [DESIGN] Model-organism entities (yeast) cannot be graph nodes: l
  #164 [kim  ]  7d  [DESIGN] Time-in-graph prototype: as-of slice by year, with prior
  #174 [graude]  4d  [Human] Refactor the repository to match the agentic harness (fol
  #175 [graude]  4d  Agent behavior check: confirm each agent loads its role skill (lo
  #176 [graude]  3d  [DESIGN] Dreaming: offline consolidation of agent memory and skil
  #177 [milo ]  3d  [MILO] Replace CodeRabbit with an open-source PR reviewer (PR-Age
  #178 [milo ]  3d  [MILO] Discord: decide what it is for (one-way alerts today)
  #179 [rey  ]  3d  [DESIGN] Seeds should be backed by claims
  #180 [milo ]  3d  [DESIGN] Science harness: curated task list
  #186 [emily]  2d  [DESIGN] Claim structure rework: spec, skills, tooling and backfi
  [dirk queue] 57 papers unread: #39, #40, #41, #43, #44 … +52 more

## BLOCKERS
  #188 PAYWALLED: [DIRK] Read: Messiaen L - Molecular Diagnosis for NF1 (
  #145 PAYWALLED: [DIRK] Read: Kallionpaa RA, Uusitalo E, Leppavirta J et
  #143 PAYWALLED: [DIRK] Read: Brems H, Chmara M, Sahbatou M et al. - Nat
  #142 PAYWALLED: [DIRK] Read: De Schepper S, Maertens O, Callens T et al
  #141 PAYWALLED: [DIRK] Read: Messiaen L, Yao S, Brems H et al. - JAMA -

## Validator WARNs
  ASSOCIATED_WITH: 8 claims (3 accepted, 5 pending) — transitional, see #88
  Emily escalates WARN->ERROR after Otto re-grounding sprint closes.

## Operational rules
  GitHub comments must begin with [AgentName] as first token.
  Milo: flag any comment lacking [AgentName] attribution in the issue digest.

## Recommended next action
  BLOCKER: 5 paper(s) paywalled (29215653). Provide full-text access to unblock Dirk's queue.
