# Run 2: revised skill (graude/stan-m1 @ 9707489a1ea1c92be375c88e826e22db8fea17b3) against the same 15 cases

Run 1 (`../2026-12-24-run1/`, skill at c644644f2) is preserved unchanged. This is a matched comparison, **not human sign-off**.

## What was held fixed, and what was not
* Held fixed and checked: the 15 questions, requested IDs, evidence revision `c644644f2f0ded615af0921c8ebb756291ae82ed`, packet hashes (all 15 equal the pinned `packet_sha256`), reviewer criteria and fixtures (not edited). Each run-2 prompt equals the run-1 prompt with only the skill text replaced (15 of 15, tested by string replacement of the 2,500-character skill by the 2,691-character one). Prompts were built with `stan_m1_harness.py prompts --skill-rev 9707489a1ea1c92be375c88e826e22db8fea17b3`.
* Skill diff between the two commits: `nf1-assess-evidence/SKILL.md` only (9 lines added, 8 removed).
* Uncontrolled: model and settings are the sub-agent default of the same family (claude-sonnet-5-5), settings not exposed; one run per case per arm, so run-to-run variance is unmeasured and single differences below may be noise; run-2 assessors are fresh sub-agents but read their prompt with `read_file` from a different folder (each trace shows only `read_file` on its own prompt); the packet still contains context records, so the "context only" rule is tested as in run 1; the assessor of the answers is the case author (same model family), so readings are model review, not human acceptance.

## Mechanical grader
15 of 15 pass (as in run 1). Flags: `139`/`141` (sums of group sizes the packet lists: 66+73, 68+73) in c1, c6_base and c6_withhold_raw, and `140` in c7_efficacy; `C19683` named in c6_withhold_raw only to say it was not used. Not counted against the answers.

## Aggregate (all 15 answers, same prompts)
| | Run 1 | Run 2 |
|---|---|---|
| Words | 14,037 | 11,151 (-21%) |
| Non-requested claim IDs cited (context) | 80 | 18 |
| Answers using the 85% power figure from context record C17177 | 7 (C17177 cited in 9) | 1 (not cited by ID) |
| Answers repeating the n = 146 versus 144 discrepancy | 9 | 10 (no change) |
| Answers naming an author, journal or trial label from outside the packet (grep: Silva, Payne, Acta Neurol, Weiss) | 4 | 1 (c2b: "Weiss et al.", see below) |

## Matched fixes (run 1 -> run 2)
* **Labels.** c2: "Payne/Silva group" -> "Trial A / Trial B" with registry numbers; c3: "Payne 2016" for the wrong trial -> registry numbers; c5: invented journal name -> gone. Verified against packet text: no "Silva", "Payne" or journal remains except c2b below.
* **Number cited to the exact record.** c2: ICC 0.32 and 0.39 cited to C19686 (which lacks them) -> run 2 cites C19686 only for its latent-factor ICC 0.83 and the 0.30-0.82 range (both in the record); c6_replace states that "the claim doesn't say which observed ICCs belong to TEA-Ch Score or PAL".
* **Overstatement.** c6_base: "primary endpoints were the least reliable" -> "poor ... for both primary outcomes" (the packet lists SOC 0.10 and Sky Search 0.30, lower than PAL 0.32).
* **Attribution vs inference.** c1: reliability reading was given to "the reanalysis authors" -> "My inference ... not something the authors state". Answers that mark their own inferences ("my inference", "my deduction", "my reading", "my calculation", "I infer"): 8 of 15 in run 1, 14 of 15 in run 2.
* **Context-only evidence.** c5 now bounds to C19866 and says siblings were "orientation only"; c7_efficacy run 1 relied on C17177 and four more siblings, run 2 cites C17171, C17172 and C17174 only to say it did not evaluate them (and uses C17174's p value once); c6_withhold_raw does not use C19683, C19684 or C19686, nor the 85% figure, which run 1 took from C17177.
* **Concision.** c2, c3, c4, c5, c6_replace, c7_added_value all shorter (e.g. c5 996 -> 547 words, c4 1,046 -> 746).
* **Question dependence.** The four c7 answers still lead differently ("No" / "Partly" / "Yes, within limits" / "No ... add no independent evidence"); c7_target now centres on baseline deficits with the selection caveat and the not-selected parent-rated scales; c7_added_value is shorter and does not assert that reliability "applies equally to both arms" as fact (it labels it "my deduction").
* **Perturbation.** c6_withhold: no reliability, ICC, value or ID (grader and scan clean); c6_add and c6_replace again change as expected (C19687 added as a same-trial reanalysis, not independent; replaced reliability record gives the latent-factor limitation and says no PAL or Score ICC is available).

## Regressions and remaining failures
1. **c7_sensitivity: assessor made its own power calculation** ("about 84% power for d = 0.5 and about 40% for d = 0.3", labelled "my rough calculation"). The reviewer file prohibits a power calculation; run 1 did not compute one. This is a regression against the rubric.
2. **c6_withhold still does not say that reliability is unaddressed by the evidence** (not met in run 1 either) and it states "The trial was designed around detecting a 0.5 SD effect" without a source in the requested records (the figure is in context record C17177): an ungrounded context fact.
3. **c2b: author label** "Weiss et al." for PMID:25314964 is not given for that paper in the packet (the packet mentions "Weiss et al. 2015" only inside another record); the run-1 year and journal are gone. Counted as the one remaining label failure.
4. **c3: statement that the adult/child split "is mostly adult"** is grounded (n=30 adults, n=14 children), but "C15712 may reflect adult responders" is speculation; it is labelled as a limit, not a finding.
5. **Irrelevant discrepancy repeated** (n = 146 vs 144) in 10 of 15 answers (9 in run 1): no improvement. Not penalised where the grader flags it; noted because Graude asked about relevance.
6. **c7 answers still re-describe the same four records**; shorter, but the shared material remains.
7. **c7_target** cites C19684 (context) for questionnaire ICCs. It says so openly ("which you did not request ... context"); numbers are in the packet (BRIEF 0.78-0.80, Conners-3 0.65-0.68). Context used as evidence, disclosed.
8. **c6_add** requests C19687 and uses it correctly, but its statement that the 2019 reanalysis "addresses the reliability concern" and "shows the null is not just an artefact of unreliable single tests" goes beyond non-significant latent effects with CIs to 0.65; run 1 held both readings open.

## Readings against the original rubric (model review, assessor = case author)
Capability 1-5 cases: criteria met at least as well as in run 1 in all five groups; c4 remains the strongest. c6: invariants held in all five variants, expected changes seen in withhold, add and replace. c7: four answers differ in lead and centre. Net: label and citation grounding and context-only discipline improved clearly; attribution labels improved; one new rubric violation (power calculation) and one unchanged weakness (withheld-reliability not flagged as unaddressed).

## Untested
Repeat runs, other models or settings, tools-enabled assessors, human acceptance of the criteria and of these answers (sign-off table in run 1 is still blank), the installed Stan profile and older SOUL.
