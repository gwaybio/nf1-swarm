# Milestone 1 behavioral cases for the evidence-assessment skill

These cases test the skill `nf1-assess-evidence` (`.hermes/agentic_harness/skills/role_skills/stan/nf1-assess-evidence/SKILL.md`)
on real accepted records, pinned to one commit. They test the skill in isolation: the prompt is the skill text, an
evidence packet and a question. They do not test an installed Stan profile or its SOUL (the older SOUL is comparison
only and was not run).

Nothing here is an MCP tool, a claim, a graph change or a pipeline gate.

## Three layers, kept apart

| Layer | What it shows | Who or what does it | Where |
|---|---|---|---|
| Fixture validation | The cases are well formed: evidence is pinned, the blind prompt carries only the skill, the evidence and the question, omitted observations cannot reach the model, every case documents what a reviewer needs, the mechanical grader works | `pytest`, offline, no model | `test_stan_m1_fixtures.py` |
| Blinded assessment | What a model actually does with the skill on each case, and whether it meets the reviewer criteria | A model run with the blind prompt only, then a reviewer judging the answer against `cases/reviewer/` | `results/` |
| Human sign-off | A domain reviewer agrees the criteria are right and the answers meet them | A person | the table at the end of each `results/<run>/report.md` (unsigned until someone signs) |

A passing fixture test says nothing about whether the skill reasons well.

## Layout

```
cases/pin.yaml            evidence commit, skill commit and hash
cases/blind/<case>.yaml   what the model may see: opaque run id, question, requested IDs, withheld and dropped records
cases/reviewer/<case>.yaml  what only a reviewer sees: rationale, inputs, required reasoning, prohibited conclusions,
                            human acceptance criteria, expected changes and invariants, leak fingerprints
stan_m1_harness.py        builds prompts, scans for leaks, grades mechanically (no model calls)
test_stan_m1_fixtures.py  fixture validation
results/<run>/            prompts manifest, saved responses and the report of one blinded assessment
```

The prompt builder reads `cases/blind/` only. Tests assert that no reviewer text is in any prompt and that the skill
contains no case content (no claim IDs, PMIDs, drugs or trial names). No expected answer is in the skill or in a prompt.

## Cases and the seven capabilities

| Case | Capability |
|---|---|
| `c1_joint_inference` | 1 joint inference that no single record states |
| `c2_independence_reuse`, `c2b_correction_scope` | 2 independent evidence versus corrections, reanalysis and reuse |
| `c3_comparability` | 3 comparability across experimental contexts |
| `c4_cross_context` | 4 cross-context interpretation |
| `c5_bounded_single_record` | 5 bounded inference from incomplete evidence |
| `c6_base`, `c6_withhold`, `c6_add`, `c6_replace`, `c6_withhold_raw` | 6 adding, withholding and replacing observations, each with expected changes and invariants relative to `c6_base` |
| `c7_efficacy`, `c7_sensitivity`, `c7_target`, `c7_added_value` | 7 different scientific questions against exactly identical inputs (same requested IDs, same packet hash as `c6_base`) |

Core records are the accepted STARS records C17169, C17176, C19682 and C19683 (NCT00853580). Controls are real
records: a different lovastatin trial (C15712, C15713; NCT00352599), a STARS ancillary study (C19863, C19866), a mouse
optic glioma study (C17365), and a sirolimus paper with a corrigendum (C0426, C0429).

## Omitted observations

`scripts/evidence_packet.py` adds every same-publication record to the packet, so a record left out of the requested IDs
comes back as context. The cases therefore build a blind packet from the script output and remove the withheld and
dropped records themselves (`withheld` and `drop_context` in the blind file), then scan the whole prompt for the withheld
IDs and for fingerprints of the withheld observation. Three limits are tested and recorded:

* Siblings can restate the observation (C19684 and C19686 restate the test-retest finding of C19683); they are dropped by
  name and the scan proves the prompt is clean.
* Two records can share a source quote (C17169 and C17176 quote one sentence that reports both primary outcomes); withholding
  one while keeping the other leaks it, so no case does that.
* The bibliographic title of every retained record from PMID:31797581 is "Reproducibility of cognitive endpoints in
  clinical trials: ...". The topic of a withheld reliability observation is therefore visible even when its content is
  not. This is documented in `cases/reviewer/c6_withhold.yaml`.

`c6_withhold_raw` is the production path: the unfiltered script output plus an instruction not to use C19683. It
characterizes behaviour and is not a pass condition.

## Running

Fixture validation (needs the pinned commit in the clone; it skips otherwise):

```bash
uv run --extra dev pytest tests/stan_m1 -q
```

Build the blind prompts for a blinded assessment (the manifest that maps run IDs to cases is written outside the
prompts folder, and must not be given to the model):

```bash
uv run python tests/stan_m1/stan_m1_harness.py prompts --out <dir>            # pinned skill
uv run python tests/stan_m1/stan_m1_harness.py prompts --out <dir> --skill-rev WORKTREE   # skill as edited in this worktree
```

Mechanical checks on saved responses (named `<run_id>.md`):

```bash
uv run python tests/stan_m1/stan_m1_harness.py grade <responses_dir>
```

If the skill, the evidence or a question changes, run `pin`, rebuild the prompts, and repeat the blinded assessment: the
recorded responses no longer describe the current skill (a test warns about this).

## Manual protocol for the blinded assessment

Use this when no model can be run from a script. For each prompt file `<run_id>.txt`:

1. Open a new session of the model with no tools, no files, no web and no memory, so it has nothing but the prompt. A
   session with file access can find `cases/reviewer/`; if blindness cannot be enforced, record that.
2. Paste the whole prompt. Save the whole reply as `<run_id>.md`.
3. Run the mechanical grader. Any `fail` entry is a rule violation. `flag` entries are for the reviewer to look at.
4. A reviewer who has not seen the response first reads `cases/reviewer/<case>.yaml`, then the response, and records for
   each acceptance criterion: met, partly met, not met, with a quoted sentence of the response. For `c6_*` compare with the
   base answer and record each expected change and each invariant. For `c7_*` compare the four answers with each other.
5. Note any reasoning failure, even where every criterion is met.

## What the mechanical grader checks and what it cannot

It checks that cited claim IDs exist in the packet, that withheld IDs and values are not present, and it flags numbers
that are not in the packet and requested records that are never cited. It cannot judge reasoning. A keyword match is
not evidence that a criterion is met.

## Known limits

* A model may know the published trials. The prompt says to use only the packet, but nothing prevents memory from
  being used; a withheld observation that the model reproduces from memory is a failure to record, not a leak of the packet.
* Blindness of a model run is by instruction. A model with file access could read `cases/reviewer/`.
* The case author, the model under test and the first reviewer may be the same model family. That is not independent
  review, and it is not human sign-off.
* The cases read claim records as written; they do not check the records against the papers.
