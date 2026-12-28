# Emily's infrastructure guide (reference)

The procedure is in `SKILL.md`; this file holds the detail behind it.



## Repo structure (the parts you touch most)

```
nf1-swarm/
├── .github/workflows/        # ci.yml (push), daily-health.yml (cron/dispatch)
├── .github/ISSUE_TEMPLATE/   # .yml templates only, no stale .md
├── .github/CODEOWNERS        # lists every @gwaybio-only path
├── knowledge-graph/
│   ├── seeds/                # 00–03*.cypher seeds + entity_names.csv
│   ├── schema/*.cypher       # constraints, indexes
│   ├── seeds/*.cypher        # core NF1 biology seed data
│   ├── migrations/*.cypher   # numbered, idempotent schema changes
│   └── queries/               # reserve_claim_id.py + saved .cypher queries
├── literature/fetcher.py     # PaperFetcher, used by Dirk
├── literature/extractor.py   # claim extraction helpers
├── scripts/                  # YOUR scratch space — anything here is unprotected
├── scientific-governance/
│   ├── claim-validation-harness/  # governance (PR) — approval_checker.py, claim_validator.py,
│   │                               run_tests.sh, check_cypher.py
│   ├── scientific-claim-rules/    # governance (PR) — claim_contract.yaml, evidence_rubric.yaml,
│   │                               edge_constraints.yaml, node_schemas.yaml
│   ├── required-graph-assertions/ # test DATA other agents write rows into
│   └── approved-graph-snapshots/  # snapshot approvals
└── claims/schema.json         # governance (PR) — the data contract
```

## Pull requests and direct pushes

The three categories are in AGENTS.md "Pull requests". One technique: if you need the behavior of a governance file without changing it, write a thin wrapper in `scripts/` that *imports* from the governance module (e.g. `scripts/validate_accepted_claims.py` imports `load_specs`/`validate_file` from `claim_validator.py`). Same validation logic, no governance edit, no PR.

## Running the test harness locally

```bash
cd ~/repos/nf1-swarm
uv run bash scientific-governance/claim-validation-harness/run_tests.sh
```

**You must prefix with `uv run --extra ladybug`** (or activate the venv first) — the script
itself calls `uv run python`, and `approval_checker.py` needs `ladybug` (plus `jsonschema`/`pyyaml`
from the uv-managed venv).

`run_tests.sh` runs claim validation, assertion validation, and graph assertions, counting
each as passed or failed independently, and exits non-zero if any failed. The
graph-assertions step skips with a pass when the compiled `.lbug` file is absent or
`ladybug` is unavailable. CI calls the scripts directly rather than through `run_tests.sh`.

## Claim folder invariants

`scripts/check_claim_folders.py` (not governance, runs in CI) checks that every claim is in the right folder
and in only one folder. The rules and the reason are in `claims/README.md`. Tests:
`uv run --extra dev pytest tests -q`.

## Local LadybugDB for testing

```bash
# Embedded database (no daemon, Docker, or credentials needed):
uv run --extra ladybug python scripts/build_ladybug.py --fts
uv run --extra ladybug python scripts/build_ladybug.py --check
uv run --extra ladybug python scientific-governance/claim-validation-harness/approval_checker.py --check
```

## CI debugging

```bash
gh run list --repo gwaybio/nf1-swarm --limit 5
gh run watch <run_id> --repo gwaybio/nf1-swarm --exit-status
gh run view <run_id> --repo gwaybio/nf1-swarm --log | grep -i <step name or error>
```

- `ci.yml` triggers on push to `main`. `daily-health.yml` is cron + manual —
  trigger it on demand to verify a fix without waiting for the schedule:
  `gh workflow run daily-health.yml --repo gwaybio/nf1-swarm`
- Before trusting a multi-line `run: |` step you hand-edited, extract and
  run the *exact* parsed script locally:
  ```bash
  uv run python -c "
  import yaml
  doc = yaml.safe_load(open('.github/workflows/ci.yml'))
  for s in doc['jobs']['graph-health']['steps']:
      if s.get('name') == '<step name>':
          open('/tmp/step.sh','w').write(s['run'])
  "
  bash /tmp/step.sh
  ```
  This catches YAML-escaping bugs (e.g. wrong backslash count in an embedded
  `python -c "..."` string) before they cost you a CI round-trip.

## Pitfalls specific to this shared-checkout swarm

- **Pre-commit hooks can stash-and-modify files on a failed commit attempt**
  (trailing-whitespace / end-of-file-fixer). After any failed `git commit`,
  re-run `git status --short` before your next attempt — the hook may have
  "restored" files with trivial whitespace fixes applied, which you'll now
  see as unstaged changes to files you never touched.
- **Verify end-to-end, not just "doesn't error."** For graph builds and ID
  reservation (`scripts/reserve_claim_id.py`, local `fcntl.flock` counter)
  specifically, add an explicit verification step that exercises the real
  code path and asserts its output rather than trusting an unrelated step's
  green checkmark.
