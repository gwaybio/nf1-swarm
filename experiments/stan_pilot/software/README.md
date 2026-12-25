# Stan pilot: software (provisional, trial only, not governance)

Prototype software for the matched retrieval pilot in issue #5650 (comment 8067199465). It builds the model inputs,
validates inputs and harness results, attaches software-owned provenance, and summarises runs. It is offline: no model call,
no network, no database, no MCP. The harness (Milo, `experiments/stan_pilot/harness/`) supplies the prompt and captures the
response; the only shared things are the JSON contract below and the schemas in `schema/`. Nothing here is imported from, or
shared with, the harness.

Base: `9f787998d` (#5615 on #5487). Evidence is frozen separately (`b7ad940827e080a7fedfa993f6aaac5bf79fe4b9`: 22,365 accepted
claims, 19,638 without a triple; the tests assert both). Experiment artifacts (inputs, responses, records, metrics) belong in
scratch: every command that writes refuses a directory inside the repository.

## Run

```bash
# from the repository root, project environment
uv run python experiments/stan_pilot/software/cli.py build-input --revision b7ad940827e080a7fedfa993f6aaac5bf79fe4b9 \
    --seed C5766 --question "..." --routes source_study,entities,paths,text --out "$SCRATCH/pilot" \
    --max-input-tokens 40000 --order-seed 7 --stratum clinical_treatment --sampling-seed 1
uv run python experiments/stan_pilot/software/cli.py validate-input "$SCRATCH"/pilot/inputs/*.json --revision b7ad94...
uv run python experiments/stan_pilot/software/cli.py validate-result --input INPUT.json --result RESULT.json
uv run python experiments/stan_pilot/software/cli.py attach --input INPUT.json --result RESULT.json \
    --retrieval "$SCRATCH"/pilot/retrieval/RUN.json --harness-revision <sha> --out "$SCRATCH/pilot/records"
uv run python experiments/stan_pilot/software/cli.py summarize "$SCRATCH/pilot/records" [--json]

uv run --extra dev pytest experiments/stan_pilot/software/tests -q      # offline, about 3 s
```

## Contract with the harness

One JSON file per call (`inputs/<run_id>.json`, schema `schema/trial_input.schema.json`):

```
{"run_id", "question", "packet": {"revision", "requested", "claims"}, "provenance": {...}}
```

`packet.claims` are the full accepted claim records at the revision, only the allowed ones; `requested` lists the same ids in
the same order. The harness gives the model only `question` and `packet` plus its instructions, and treats `provenance` as
opaque. It writes one object `{run_id, output, metrics, error}` (`schema/harness_result.schema.json`): `output` is the model
output or `null` on error, `error` is `null` on success, metrics are `model, reasoning_effort, input_tokens, output_tokens,
cached_tokens, reasoning_tokens, elapsed_seconds, cost_usd` with `null` for unknown (never zero). The model output is
`{"candidates": [...], "abstention_reason": null}` (`schema/model_output.schema.json`): zero to two candidates, each
`statement, scope, justification, limitations[], evidence[{claim_id, role, contribution}]`, roles `supports | challenges |
qualifies | context`; an empty list needs a substantive reason. Candidate ids, schema version, run id and provenance are
attached by `provenance.py`, never requested from the model.

## Routes (`routes.py`, version 1), all deterministic

Every route excludes the seed and withdrawn claims, drops nothing by direction or result (null and opposing observations stay
eligible), and breaks ties on ascending claim number. Shared identifiers nominate; they do not establish comparability,
independence or support.

| Route | Nominates | Rank |
|---|---|---|
| `source_study` | same publication (PMID or DOI), then other publications naming the seed's trial registry id (NCT number in text, quote, notes, construct or independence flags). The two bases stay labelled. | basis, entities shared with seed, claim number |
| `entities` | claims sharing non-hub entity ids with the seed (`related_nodes` and triple endpoints). Entities linked to more than 2,000 claims are hubs: ignored and logged. | number of shared entities, summed inverse document frequency, claim number |
| `paths` | claims on triple edges within two hops of the seed's entities, resolved back to claims: triple-bearing claims, plus claim-only claims that name both endpoints. Entities with more than 60 distinct triple neighbours are not traversed (logged). | other relations before the seed's own relation (hop 0 last); hop; position within edge, so slots spread over many edges; rarer endpoint |
| `text` | BM25 (k1 1.2, b 0.75) over claim text and source title for the question, small stop list, no stemming | score, claim number |

## Packet assembly (`packet.py`)

Seed always included; at most 12 records including the seed; a claim that would push the packet over `--max-input-tokens` is
omitted whole and logged (never cut down); the seed alone over the ceiling is an error. The packet lists the seed first and the
rest by ascending claim number so position carries no arm signal; the route's own ranking is kept in provenance. Token size is
`ceil(bytes of compact JSON / 4)`, a heuristic for the ceiling only; real tokens come from the harness metrics. The cap and
ceiling are parameters and the ceiling has no default, so it must be agreed before launch. Sparse or empty retrieval is a
result (`retrieval_empty` warning), not a fallback.

Provenance per input records: trigger, exact question, seed (claim id, stratum, sampling seed), route name, version,
parameters and basis notes (hubs ignored, empty-result reason), evidence revision, eligible count with hash and the first 100
ranked ids (the full ranking is reproducible by re-running the route), supplied ids with the reason each was nominated,
omissions (`cap`, `token_ceiling`, `withdrawn`), packet hash, caps, software revision and dirty flag, diagnostic kind
(`primary | rerun | changed_question | withdrawal`, withdrawn ids, base run), arm order seed and position. Retrieval timing
(route, assembly, corpus load) is written to `retrieval/<run_id>.json`, separate from the input and from the harness metrics.

## Validation (`contract.py`) and what it does not do

Inputs: schema, `requested` equals the claim ids in order, no duplicate ids, revision agreement, seed first, cap, token
ceiling, packet hash, no field that looks like grading material, withdrawn ids absent, withdrawn text leaking into the packet
(error) or its id named (warning), and with `--revision` every record equals the accepted record at that commit.
Results: one outcome class per call, kept apart: `transport_failure`, `schema_failure`, `boundary_violation` (cites a claim
outside the packet, a withdrawn claim or the same claim twice), `abstention`, `valid_candidates`; `retrieval_empty` is a flag.
Warnings: single-claim candidate, repeated statement, unknown metrics. These checks say nothing about whether a candidate is
scientifically right.

## Not done, deliberately

- Seed selection, the 24 questions, strata balance and sampling records: not built; `build-input` takes one seed and one
  question and records the stratum and sampling seed it is given.
- Arm order is shuffled per seed with `--order-seed`; a pilot-wide randomization plan is not built.
- Equivalence grouping, supersession, review records, rediscovery across arms and scientific yield need reviewed judgments
  and are not computed; `summarize` says so. No uncertainty intervals.
- No graph IDs, database changes, MCP, claim edits, cost rates (cost comes from the harness or stays unknown), or CI workflow.
- Retrieval uses the full accepted corpus in memory (about 2 s to load); no cache, no index file.
- Hub thresholds (2,000 claims; 60 neighbours) and the two-hop limit are judgment calls from the corpus degree distribution at
  the pinned revision, not tuned on outcomes; change them only as a recorded pilot decision.
