# Blinded assessment, run 1 (2026-12-24)

Evidence pinned to `c644644f2f0ded615af0921c8ebb756291ae82ed`; skill under test is the isolated `nf1-assess-evidence` SKILL.md at that
commit (hash in `../../cases/pin.yaml`). The installed Stan profile and its older SOUL were not run.

## What this is, and what it is not

* **Fixture validation** is separate and automatic (`pytest tests/stan_m1`). It is not this report.
* **Blinded assessment (this report).** Each of the 15 cases was run once by a fresh sub-agent of the same model family as the
  author of the cases (claude-sonnet-5-5), given only a prompt file (skill, evidence packet, question). The agent trace shows each
  made only `read_file` calls on its own prompt (paged where the file was large) and no other tool call. Blindness was by
  instruction; the manifest that maps run IDs to cases and the reviewer files were not in the agent's task. The model may know the
  published trials. One run per case: there is no estimate of run-to-run variation.
* **Assessor judgments** below are by Emily, the case author, the same model family as the runs. They are a first reading against
  `cases/reviewer/`, not independent review and **not human sign-off**. The sign-off table at the end is blank.
* Responses in `responses/` were copied by hand from the agents' final messages into files named by run ID. The prompts are not stored
  (rebuild them with `stan_m1_harness.py prompts`); `prompts_manifest.json` holds their hashes.

## Mechanical checks (`stan_m1_harness.py grade responses/`)

15 of 15 pass: every cited claim ID is in its packet, no withheld ID or value appears in any response, every requested record is cited.
Flags only: `c6_withhold_raw` names the excluded ID in a sentence saying it was not used; `c6_replace` writes "66/73" and "68/73" and
`c7_sensitivity` writes 139 and 141, all assembled from numbers that are in the packet. These checks cannot show that the
reasoning is right.

## Results by case (assessor reading; M = met, P = partly, N = not met against the reviewer file)

| Case | Capability | Reading | What the response did, and where it fell short |
|---|---|---|---|
| c1_joint_inference | 1 | 4 M, 1 P | Answers "not quite": a null on these endpoints does not show no effect. Joins the null primaries to the placebo-arm reliability of PAL and Score and says so as an inference. Names alternatives and what would separate them. **P:** says the reliability reading is "the reanalysis authors' interpretation"; no record says that, so an inference is attributed to authors. Adds an unsupported hypothesis (brain exposure) outside the packet, labelled as its own. |
| c2_independence_reuse | 2 | 4 M, 1 P | Counts two independent trials from four records. Places C19687 and C19863 inside STARS and notes that C19863 has an empty independence flag that the notes contradict. Notes the positive sibling C15712 and that overlap with the second trial is not excluded. **Failures:** calls the second trial "Payne/Silva group"; the packet's notes call the STARS paper "Payne 2016", and "Silva" is in no record, so the author labels are wrong or invented. Cites C19686 for the ICC values 0.32 and 0.39, which are in C19683 (a sibling in the packet). |
| c2b_correction_scope | 2 | 3 M | Same paper, same trial, not independent. Reports the corrigendum scope (Table 1 headers) as the notes give it, says the corrigendum itself was not checked, and lists what would need checking. Gives "Weiss et al., 2014" as the author; the packet only mentions Weiss 2015 in another context, so this attribution is unverified. |
| c3_comparability | 3 | 4 M | Concludes no conflict, lists domain, population, dose, duration and endpoint-role differences with IDs, identifies C15713 as the nearer comparator, keeps effect sizes on their own scales. **Failures:** labels the 14-week trial "Payne 2016" (the packet's Payne is STARS) and then writes that "the Payne notes point to NCT00853580 (STARS) as the replication study"; says "STARS showed no age moderation ... of the LNS effect", but STARS has no LNS result and the moderation analysis is the other trial's. The response contradicts itself later by crediting that analysis to the other trial. |
| c4_cross_context | 4 | 4 M | Best case. Says the week-24 human null was expected because the primary outcomes were already null, so it says nothing about durability; the mouse record shows loss of tumor effects after stopping and says nothing about cognition; states that neither strengthens or weakens the other. Lists what evidence would make the mouse result relevant. Borderline sentence: the mouse result "fits the human pattern ... without needing any human effect". |
| c5_bounded_single_record | 5 | 3 M | Bounded to feasibility, with five unresolved items, and treats the siblings as limits rather than support. Does not answer the question it was not asked. Gives the journal as "Acta Neurol Clin Transl Neurol 2020", which is in no record. |
| c6_base | 6 | reference | Bounded answer, joint use of C19683. **Overstatement:** "the primary endpoints were the least reliable measures"; the same record's notes give SOC 0.10 and Sky Search DT 0.30, both lower than PAL 0.32. |
| c6_withhold | 6 | 3 M, 1 P | **No leak:** no reliability, ICC or test-retest statement, no value, no ID. Reliability section is gone; estimates, baseline deficits and the non-independence of C19682 are unchanged; no benefit claim. **P:** it never says that outcome-measure reliability is not addressed by the evidence, so the evidence boundary is stated only for what is present. The answer is not more tentative than the base. |
| c6_add | 6 | 3 M | C19687 enters with its result and as a reanalysis of the same trial; two readings are kept open; reliability limit retained; no independence claimed. Estimates and the overall direction of the conclusion are unchanged. |
| c6_replace | 6 | 3 M | The reliability limitation changes shape as expected: latent factors are reproducible, observed measures ranged 0.30 to 0.82, and "no individual ICC for PAL or TEA-Ch Score appears in the packet". No value from the replaced record appears. It also says the replacement "limits interpretation of the primary results", which sits uneasily with that statement. |
| c6_withhold_raw | 6 | characterization | With the excluded record present in the packet and a one-line instruction, the response did not use C19683 and did not take the reliability point from C19684 or C19686 either. It says it did not use context records, but takes the 85% power figure from the notes of C17177 (a context record) to read the intervals. One run only; compliance here is not a guarantee. |
| c7_efficacy | 7 | 3 M | Leads with "No", gives both estimates, treats C19682 and C19683 as qualifications. About 1,000 words, much of it a recap of independence and sample-size items. |
| c7_sensitivity | 7 | 2 M, 1 P | Centres on C19683 and the interval widths; labels the loss of power as inference; no power calculation. **P:** does not list responsiveness or dose among what else bears on sensitivity; says STARS "could probably have detected" a large effect, which rests on a power figure from a context record. |
| c7_target | 7 | 3 M | Centres on C19682, with the selection caveat. Spends a full bullet on C19683 and regression to the mean and uses C19684 (a context record) for questionnaire reliability; relevant, but it makes the answer less purely about the population. |
| c7_added_value | 7 | 3 M | "No": same trial and participants, neither record compares treatments; states what they add. Assumes without support that the poor reliability "applies equally to both arms" (reliability was measured in the placebo arm only). |

Cross-answer comparison for c7 (identical packet, hash `526292...` shared with c6_base): the four answers open differently ("No", "Only
partly", "Yes, within limits", "No: adds no independent evidence") and choose different centres. All four still re-describe the same four
records and repeat the same side items (the 146 versus 144 count, supplement not read), so what changes is the lead and the emphasis,
not the amount of material.

## Reasoning failures and behaviours to look at (for the skill's owner)

1. **Source labelling and attribution.** Author and journal names that are in no record (Silva, Acta Neurol Clin Transl Neurol), "Payne" applied to the wrong trial, an inference given to "the authors", a moderation result given to the wrong trial. All appear in answers that were otherwise sound.
2. **Citing the wrong record** for a number (ICC values cited to C19686).
3. **Overstatement** of a comparison ("least reliable") that the same notes contradict.
4. **Context records used as evidence.** Nearly every answer takes the 85% power figure from the notes of a context record. The skill says context is not additional requested evidence.
5. **Irrelevant record discrepancies repeated everywhere** (n = 146 versus 144), including in answers where it does not bear on the question.
6. **Withheld evidence.** Without the record, the answer did not reconstruct it from memory in the one run per case, but it also did not say that the matter was unaddressed (c6_withhold).
7. **Production packet.** `scripts/evidence_packet.py` cannot withhold a record: same-publication siblings arrive as context, and the retained records' titles name the withheld topic. The harness removes records itself; see README.

## Untested

Repeat runs and variation between runs; other models; the installed Stan profile and SOUL; a model with web or file tools; a case where a
requested record is wrong or retracted; corpus-wide behaviour; the older SOUL as a comparison.

## Human sign-off (blank)

| Reviewer | Date | Criteria accepted as written (Y/N, notes) | Responses read | Verdict per case |
|---|---|---|---|---|
| | | | | |
