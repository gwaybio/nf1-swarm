# Graph design decisions and process pitfalls

## Time in the graph
- Implemented: claim files carry source_date and source_year (all accepted have both); Publication nodes carry year. Live Claim nodes carry NO source_year and NO source_quote (the writer never stored them), so a time slice dates a claim through its Publication until the builder writes `source_date` and `source_year` on the Claim node (DESIGN.md G2d). An edge's `first_reported` is derived from the earliest `source_date` among its claims.
- A read-only as-of-year slice works today: `scripts/graph_as_of.py` (an edge is in the slice if at least one of its claim_ids belongs to a claim dated at or before the cutoff).
- Two clocks, no history inside the graph (DESIGN.md B6): the paper clock is in the graph; the curation clock ("what had we accepted on date D") is a rebuild of the graph from the claim files at the git commit of D. No ClaimEvent nodes, dated edge versions or snapshot storage are added.
- Seed nodes and edges have no claim and so no year, with one exception: `graph_as_of.py` dates a claim-less edge by its `approval_date` property (ISO). Every other seed node and edge appears in NO slice.

## Keep rare facts simple (Gregory's standing steer)
- When a thing exists a handful of times (two drug approvals for the whole disease), represent it as seed data with `source` and a date property on the edge. Do NOT propose a new evidence type, strength tuning, or harness for it. Count the instances before proposing machinery.
- Check an agent's proposed `evidence_type` and `evidence_strength` against `evidence_rubric.yaml` before relaying: a regulatory decision is not a clinical study, strength 4 means a single well-powered clinical study, several independent cohorts or replicated preclinical work (strength 5 needs independent replication), and a DOI field must never carry a URL. Choosing the number that makes a rule pass is the failure.
- Seeds stay (Gregory declined deleting them; two protected files assert six seed facts against a bootstrapped graph: NF1 gene, neurofibromin, RAS/MAPK pathway, NF1 disease with OMIM id, ENCODES, PART_OF). A seed fact that is wrong (an unsourced trial summary) is removed by editing the seed; every entity node is keyed by its CURIE in one `id` property (DESIGN.md G3a, node_schemas.yaml v2.0).
- Seed edge keys must match the key the migrations coalesce on (`result_polarity` is part of it, Disease merged by name then given its mondo_id), or bootstrap creates a second node or edge.

## Consistency fixes and the temporal arc
- Before relaying an agent's graph 'consistency fix', ask what it does to the temporal arc of knowledge: a fix that moved the only record of an approval to 'in trials' was a regression of knowledge.

## Applying changes to the live graph
- Seeds load only at bootstrap, and bootstrap replays EVERY migration, so never run it on the live graph to apply one step (it would also apply any held migration). Apply a single migration or seed statements in one committed transaction after a rolled-back dry run, and require before/after counts, an idempotent second run, and a re-read of the live graph afterwards.
- Editing an accepted claim file does not update the live graph. Compare `claim_text` file vs node after every accepted-claim edit; a dry-run-by-default sync script does it for `claim_text` only. The stored `notes` property drifts and is not synced.
- The claim-only writer looks nodes up by CURIE property, the direct-edge path creates bare name-keyed nodes; node_schemas.yaml v2.0 keys Gene on its NCBIGene `id`, so a yeast gene is a valid Gene node (`hgnc_id` is optional). Rey's interim rule: the writer skips missing related nodes with a warning; add a safeguard that it still errors when NO related node resolves (the claim would land attached to nothing). Organism-tagged nodes are a tracked low-priority issue.

## Git / process pitfalls
- push.default=upstream + branch upstream origin/main makes `git push origin <b>` update main. Always push `<b>:<b>`; the pre-push hook refuses main unless `NF1_ALLOW_MAIN_PUSH=1`. Gregory accepts main pushes on non-protected paths and is revisiting the whole PR and push strategy; build nothing for it until he says.
- Local hooks and git config live outside the repository, so GitHub Actions runners never have them. Nightly jobs push to main from a fresh clone and are not affected by the hook; read the workflow file before accepting an agent's claim that a guard blocks CI or needs a bypass variable.
- node_schemas.yaml lives in scientific-governance/scientific-claim-rules/, so changes to it are scientific-governance PRs, even when an agent says it is not protected.
- Rey and Kim have pushed to main when asked for a PR; verify with git log origin/main after each agent report.
- Image-only paywalled PDFs: Dirk needs `uv sync --extra literature` (marker-pdf, ~4GB, his worktree) and `text_cleaner.py --force-ocr`; 'verbatim' then means against OCR text, so gene names and numbers need a page-image check by Archie before claims are accepted.
- Agent-notification turns hit the 4-message loop guard; queue sends for the user's next turn.
