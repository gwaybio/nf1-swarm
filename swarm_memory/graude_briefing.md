# Graude Session Briefing
Generated: 2026-12-04 02:48 UTC  |  Load this file first. Do not call gh issue list.

## Main CI
  main CI green
  last runs: ba37711=success  f9b83c4=success  cfb6c71=failure  d14788c=failure  09dfa47=failure

## Pipeline
  accepted: 29  pending: 161  rejected: 34
  papers queued: 56  blocked (paywalled): 4

## Recent commits
  94548af chore(milo): nightly dream consolidation 2026-12-03
  ba37711 fix(dream): set GH_TOKEN, fail when gh fails, report main CI in the briefing
  f9b83c4 fix(test): claim-only test checks the rule, not a snapshot of which claims are claim-only (#171)

## Open issues
  #  4 [emily] 16d  [EMILY] Neo4j log rotation
  # 69 [graude] 12d  [EMILY] Contract pre-flight validation script for claim extractio
  # 74 [graude] 12d  [DESIGN] Replace ABOUT edges with typed Biolink predicates — dual
  # 75 [graude] 12d  [DESIGN] Dual-encoding graph schema: typed edges + reified Claim 
  # 77 [emily]  6d  [DESIGN] Rename testing/ -> scientific-governance/ with descripti
  # 80 [emily]  6d  [EMILY] Semantic validation layer: SRI Node Normalizer check at K
  # 81 [emily]  6d  [EMILY] CI: validate only changed claims on each push (not full s
  # 82 [emily]  6d  [EMILY] Provenance integrity check: Neo4j graph vs claims/accepte
  # 84 [emily]  6d  [EMILY] Fix seed file: Plexiform neurofibroma should be Disease n
  # 85 [emily]  5d  [EMILY] KIM_GUIDE.md: edge_type in related_nodes must use valid v
  # 94 [graude]  5d  [ENGINEERING] CodeRabbit completion signal: detect paused/skipped
  #132 [rey  ]  5d  [DESIGN] Secondary-source claims as leads: source_tier, cited PMI
  #135 [emily]  4d  [REY][EMILY] Build option B: source_tier and cited_pmids for seco
  #137 [rey  ]  4d  [DESIGN] Outcome, safety and null-result claims have no graph rep
  #138 [emily]  4d  [OTTO][EMILY] C0031/C0032 object is a Gene but ACTIVATES needs a 
  #159 [rey  ]  2d  [DESIGN] Time in the graph: ClaimEvent not built, source_date mos
  #162 [emily]  1d  [DESIGN] Revisit main-push guards: path-scoped instead of a blank
  #163 [graude]  1d  [DESIGN] Model-organism entities (yeast) cannot be graph nodes: l
  #164 [kim  ]  1d  [DESIGN] Time-in-graph prototype: as-of slice by year, with prior
  #166 [graude]  1d  [Human] Rethink harnessing and other strategies
  #167 [graude]  0d  [INFRA] main history rewritten 2026-12-03: what every agent must 
  [dirk queue] 56 papers unread: #39, #40, #41, #43, #44 … +51 more

## BLOCKERS
  #145 PAYWALLED: [DIRK] Read: Kallionpaa RA, Uusitalo E, Leppavirta J et
  #143 PAYWALLED: [DIRK] Read: Brems H, Chmara M, Sahbatou M et al. - Nat
  #142 PAYWALLED: [DIRK] Read: De Schepper S, Maertens O, Callens T et al
  #141 PAYWALLED: [DIRK] Read: Messiaen L, Yao S, Brems H et al. - JAMA -

## Validator WARNs
  ASSOCIATED_WITH: 9 claims (8 accepted, 1 pending) — transitional, see #88
  Emily escalates WARN->ERROR after Otto re-grounding sprint closes.

## Operational rules
  GitHub comments must begin with [AgentName] as first token.
  Milo: flag any comment lacking [AgentName] attribution in the issue digest.

## Recommended next action
  BLOCKER: 4 paper(s) paywalled (29215653, 17704776). Provide full-text access to unblock Dirk's queue.
