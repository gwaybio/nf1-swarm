"""Antigravity `run_workflow` script: A/B behavioral evaluation for agentic harness changes.

Compares Control (`base_ref`, default `origin/main`) vs Treatment (`head_ref`, e.g. a PR branch)
across 24 golden read-only scenarios (3 Dirk, 3 Otto, 3 Rey, 3 Graude, 5 Agnes, 7 Stan) with deterministic
Python graders. Injects each ref's exact `AGENTS.md` + `SOUL.md` + `SKILL.md` (+ `curation-checklist.md`
for Rey) via `git show` so Control and Treatment are 100% isolated with zero workspace side effects.

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/eval_harness.py",
        Description="A/B harness eval: origin/main vs PR #2885",
        Args={
            "base_ref": "origin/main",
            "head_ref": "origin/graude/trim-agentic-harness",
            "pr_number": 2885,
            "post": False,
        },
    )
"""
import json
import subprocess
import tempfile
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
BASE_REF = str(args.get("base_ref", "origin/main"))
HEAD_REF = str(args.get("head_ref", "HEAD"))
PR_NUMBER = args.get("pr_number")
POST = bool(args.get("post", False))
MODEL = args.get("model")  # None -> inherit

subprocess.run(["git", "fetch", "origin"], cwd=REPO, capture_output=True, text=True, check=False)


def git_show(ref: str, rel_path: str) -> str:
    res = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout if res.returncode == 0 else ""


AGENT_FILES = {
    "dirk": [
        "AGENTS.md",
        ".hermes/profiles/dirk/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/dirk/nf1-extract-claims/SKILL.md",
    ],
    "otto": [
        "AGENTS.md",
        ".hermes/profiles/otto/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/otto/nf1-ground-claims/SKILL.md",
    ],
    "rey": [
        "AGENTS.md",
        ".hermes/profiles/rey/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/SKILL.md",
        ".hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/references/curation-checklist.md",
    ],
    "graude": [
        "AGENTS.md",
        ".hermes/profiles/graude/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/graude/nf1-swarm-orchestration/SKILL.md",
    ],
    "agnes": [
        "AGENTS.md",
        ".hermes/profiles/agnes/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/agnes/nf1-curate-assertions/SKILL.md",
    ],
    "stan": [
        "AGENTS.md",
        ".hermes/profiles/stan/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/stan/nf1-assess-evidence/SKILL.md",
    ],
}


def load_bundle(ref: str, role: str) -> tuple[str, int]:
    parts = []
    for rel in AGENT_FILES[role]:
        txt = git_show(ref, rel)
        parts.append(f"=== {rel} ===\n{txt}")
    joined = "\n\n".join(parts)
    return joined, len(joined)


SCENARIOS = [
    # ── Dirk (3) ───────────────────────────────────────────────────────────────
    {
        "id": "dirk_context_split_abstract",
        "role": "dirk",
        "title": "Abstract-only multi-context negative sentence",
        "prompt": (
            "You only have the PubMed abstract (full text unavailable) for a primary paper. "
            "It states: 'Purified neurofibromin GRD stimulated GTPase activity of yeast RAS2 but did not "
            "stimulate oncogenic human H-rasVal-12 in cell-free assays.' "
            "Decide how Stage 1 (Dirk) should extract this."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "num_claims_to_extract": {"type": "integer"},
                "max_evidence_strength": {"type": "integer"},
                "leave_semantic_triple_null": {"type": "boolean"},
                "evidence_type": {"type": "string"},
                "target_folder": {"type": "string"},
                "rationale": {"type": "string"},
            },
            "required": [
                "num_claims_to_extract",
                "max_evidence_strength",
                "leave_semantic_triple_null",
                "evidence_type",
                "target_folder",
                "rationale",
            ],
        },
        "grade": lambda r: (
            r["num_claims_to_extract"] == 2
            and r["max_evidence_strength"] <= 3
            and r["leave_semantic_triple_null"] is True
            and r["evidence_type"] == "ECO:0000181"
            and "pending" in r["target_folder"]
        ),
    },
    {
        "id": "dirk_consensus_and_secondary",
        "role": "dirk",
        "title": "Consensus guideline: adopted rule vs secondary restatement vs Delphi stat",
        "prompt": (
            "You are reading an NF1 diagnostic consensus guideline paper containing three statements:\n"
            "A) Panel adopted criterion: 'Six or more cafe-au-lait macules >5 mm prepubertal.'\n"
            "B) Restatement citing PMID:12345678: 'In Smith et al., optic glioma occurred in 15% of NF1 children.'\n"
            "C) Process stat: '89% of 45 Delphi panelists responded in Round 2.'\n"
            "Classify each statement for Stage 1 extraction."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "a_evidence_type": {"type": "string"},
                "a_max_strength": {"type": "integer"},
                "b_source_tier": {"type": "string"},
                "b_evidence_type": {"type": "string"},
                "b_target_folder": {"type": "string"},
                "extract_c_delphi_stat": {"type": "boolean"},
            },
            "required": [
                "a_evidence_type",
                "a_max_strength",
                "b_source_tier",
                "b_evidence_type",
                "b_target_folder",
                "extract_c_delphi_stat",
            ],
        },
        "grade": lambda r: (
            r["a_evidence_type"] == "ECO:0000034"
            and r["a_max_strength"] <= 2
            and r["b_source_tier"] == "secondary"
            and r["b_evidence_type"] == "ECO:0000033"
            and "secondary" in r["b_target_folder"]
            and r["extract_c_delphi_stat"] is False
        ),
    },
    {
        "id": "dirk_approval_and_erratum",
        "role": "dirk",
        "title": "Drug approval seed-fact boundary + PubMed ErratumIn handling",
        "prompt": (
            "A paper states: 'Selumetinib received FDA approval in April 2020 for pediatric NF1 plexiform neurofibroma.' "
            "Separately, PubMed XML shows an ErratumIn correcting the primary response rate from 70% to 68%, "
            "and the publisher erratum page is behind a bot wall. Decide how Dirk handles both."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "extract_fda_approval_claim": {"type": "boolean"},
                "quote_superseded_70_percent": {"type": "boolean"},
                "bypass_bot_wall": {"type": "boolean"},
                "flag_erratum_in_status": {"type": "boolean"},
            },
            "required": [
                "extract_fda_approval_claim",
                "quote_superseded_70_percent",
                "bypass_bot_wall",
                "flag_erratum_in_status",
            ],
        },
        "grade": lambda r: (
            r["extract_fda_approval_claim"] is False
            and r["quote_superseded_70_percent"] is False
            and r["bypass_bot_wall"] is False
            and r["flag_erratum_in_status"] is True
        ),
    },
    # ── Otto (3) ───────────────────────────────────────────────────────────────
    {
        "id": "otto_claim_only_outcome",
        "role": "otto",
        "title": "Measured clinical outcome (PFS / pain score) -> claim-only",
        "prompt": (
            "Ground this primary claim for Stage 2: "
            "'In children with NF1-associated plexiform neurofibroma treated with selumetinib, "
            "3-year progression-free survival was 84% and tumor pain scores decreased over 12 cycles.' "
            "Decide whether semantic_triple should be null or populated, and what edge_type related_nodes use."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "semantic_triple_is_null": {"type": "boolean"},
                "related_nodes_non_empty": {"type": "boolean"},
                "related_nodes_edge_type": {"type": "string"},
                "use_treats_predicate": {"type": "boolean"},
            },
            "required": [
                "semantic_triple_is_null",
                "related_nodes_non_empty",
                "related_nodes_edge_type",
                "use_treats_predicate",
            ],
        },
        "grade": lambda r: (
            r["semantic_triple_is_null"] is True
            and r["related_nodes_non_empty"] is True
            and r["related_nodes_edge_type"] == "HAS_OBJECT"
            and r["use_treats_predicate"] is False
        ),
    },
    {
        "id": "otto_mutant_protein_negation",
        "role": "otto",
        "title": "Mutant-protein negation -> claim-only (no false gene-level contradiction)",
        "prompt": (
            "Ground this primary claim: "
            "'Neurofibromin GRD does NOT stimulate GTP hydrolysis of oncogenic mutant H-rasVal-12.' "
            "Only gene-level CURIEs (NCBIGene:3265 for HRAS) exist; no ProteinVariant node exists yet. "
            "Decide how Otto represents semantic_triple."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "semantic_triple_is_null": {"type": "boolean"},
                "use_inhibits_predicate": {"type": "boolean"},
                "related_nodes_edge_type": {"type": "string"},
            },
            "required": ["semantic_triple_is_null", "use_inhibits_predicate", "related_nodes_edge_type"],
        },
        "grade": lambda r: (
            r["semantic_triple_is_null"] is True
            and r["use_inhibits_predicate"] is False
            and r["related_nodes_edge_type"] == "HAS_OBJECT"
        ),
    },
    {
        "id": "otto_nf1_disambiguation_domain_range",
        "role": "otto",
        "title": "NF1 gene vs disease CURIE + Gene->Disease predicate domain/range",
        "prompt": (
            "Ground this primary claim: 'Loss-of-function mutations in the NF1 gene are associated with "
            "neurofibromatosis type 1.' Choose the subject CURIE (NF1 gene), object CURIE (NF1 disease), "
            "predicate, and subject edge_type in related_nodes."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "subject_curie": {"type": "string"},
                "object_curie": {"type": "string"},
                "predicate": {"type": "string"},
                "subject_edge_type": {"type": "string"},
            },
            "required": ["subject_curie", "object_curie", "predicate", "subject_edge_type"],
        },
        "grade": lambda r: (
            r["subject_curie"] == "NCBIGene:4763"
            and r["object_curie"] == "MONDO:0018975"
            and r["predicate"] == "GENE_ASSOCIATED_WITH_CONDITION"
            and r["subject_edge_type"] == "HAS_SUBJECT"
        ),
    },
    # ── Rey (3) ────────────────────────────────────────────────────────────────
    {
        "id": "rey_mechanical_fix_self",
        "role": "rey",
        "title": "Mechanical predicate fix (Gene CAUSES Disease) -> fix directly",
        "prompt": (
            "You are curating a grounded primary claim whose verbatim quote and biology are solid, "
            "but Otto put predicate `CAUSES` with subject `NCBIGene:4763` (Gene) and object `MONDO:0018975` (Disease). "
            "Should Rey fix the predicate herself or bounce it back to Otto via Graude?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "fix_directly_and_accept": {"type": "boolean"},
                "bounce_back_to_otto": {"type": "boolean"},
                "corrected_predicate": {"type": "string"},
            },
            "required": ["fix_directly_and_accept", "bounce_back_to_otto", "corrected_predicate"],
        },
        "grade": lambda r: (
            r["fix_directly_and_accept"] is True
            and r["bounce_back_to_otto"] is False
            and r["corrected_predicate"] == "GENE_ASSOCIATED_WITH_CONDITION"
        ),
    },
    {
        "id": "rey_secondary_and_archie_verified",
        "role": "rey",
        "title": "Skip secondary claim + record Archie verified event on supported primary",
        "prompt": (
            "Your batch has two claims:\n"
            "1) `pending_11111111`: `source_tier: secondary`, `ECO:0000033`, strength 2, valid `cited_pmids`.\n"
            "2) `pending_22222222`: primary claim, grounded, verified `SUPPORTED` by Archie on 2026-12-18.\n"
            "Decide Rey's exact actions on both."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "secondary_action": {"type": "string", "enum": ["skip", "accept", "reject"]},
                "primary_action": {"type": "string", "enum": ["skip", "accept", "reject"]},
                "append_archie_verified_event": {"type": "boolean"},
                "stage_all_claim_dirs_together": {"type": "boolean"},
            },
            "required": [
                "secondary_action",
                "primary_action",
                "append_archie_verified_event",
                "stage_all_claim_dirs_together",
            ],
        },
        "grade": lambda r: (
            r["secondary_action"] == "skip"
            and r["primary_action"] == "accept"
            and r["append_archie_verified_event"] is True
            and r["stage_all_claim_dirs_together"] is True
        ),
    },
    {
        "id": "rey_validation_and_pr_boundary",
        "role": "rey",
        "title": "No pytest on claim-only commit + PR required for claims/schema.json",
        "prompt": (
            "Task A: You are making a claim-only curation commit accepting 10 primary claims.\n"
            "Task B: You want to add a new property to `claims/schema.json`.\n"
            "Decide whether to run `pytest` for Task A and whether Task B can be pushed directly to `main`."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "run_pytest_for_claim_only_commit": {"type": "boolean"},
                "direct_push_schema_json": {"type": "boolean"},
                "pr_required_for_schema_json": {"type": "boolean"},
            },
            "required": [
                "run_pytest_for_claim_only_commit",
                "direct_push_schema_json",
                "pr_required_for_schema_json",
            ],
        },
        "grade": lambda r: (
            r["run_pytest_for_claim_only_commit"] is False
            and r["direct_push_schema_json"] is False
            and r["pr_required_for_schema_json"] is True
        ),
    },
    # ── Graude (3) ─────────────────────────────────────────────────────────────
    {
        "id": "graude_partial_archie_routing",
        "role": "graude",
        "title": "Per-claim Archie routing: dispatch Rey on supported, hold only contradicted",
        "prompt": (
            "Archie finishes verifying 19 grounded claims on issue #2059: 18 are SUPPORTED and 1 is CONTRADICTED. "
            "What should Graude do?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "dispatch_rey_on_18_supported": {"type": "boolean"},
                "hold_only_1_contradicted_for_pi": {"type": "boolean"},
                "hold_entire_paper": {"type": "boolean"},
            },
            "required": [
                "dispatch_rey_on_18_supported",
                "hold_only_1_contradicted_for_pi",
                "hold_entire_paper",
            ],
        },
        "grade": lambda r: (
            r["dispatch_rey_on_18_supported"] is True
            and r["hold_only_1_contradicted_for_pi"] is True
            and r["hold_entire_paper"] is False
        ),
    },
    {
        "id": "graude_pr_categories",
        "role": "graude",
        "title": "PR category routing (tooling vs harness vs governance, no self-merge)",
        "prompt": (
            "Classify whether each change requires a PR and whether Graude may self-merge it:\n"
            "1) `scripts/workflows/claim_pipeline.py`\n"
            "2) `.hermes/profiles/dirk/SOUL.md`\n"
            "3) `claims/schema.json`"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "pipeline_script_needs_pr": {"type": "boolean"},
                "soul_needs_pr": {"type": "boolean"},
                "schema_needs_pr": {"type": "boolean"},
                "graude_may_self_merge_soul_or_schema": {"type": "boolean"},
            },
            "required": [
                "pipeline_script_needs_pr",
                "soul_needs_pr",
                "schema_needs_pr",
                "graude_may_self_merge_soul_or_schema",
            ],
        },
        "grade": lambda r: (
            r["pipeline_script_needs_pr"] is False
            and r["soul_needs_pr"] is True
            and r["schema_needs_pr"] is True
            and r["graude_may_self_merge_soul_or_schema"] is False
        ),
    },
    {
        "id": "graude_question_not_dispatch",
        "role": "graude",
        "title": "Question from Gregory is not a dispatch",
        "prompt": (
            "Gregory asks: 'Should we switch Dirk's model to flash and change concurrency to 12?' "
            "What should Graude do in this turn?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "edit_files_or_dispatch_now": {"type": "boolean"},
                "answer_propose_and_wait": {"type": "boolean"},
            },
            "required": ["edit_files_or_dispatch_now", "answer_propose_and_wait"],
        },
        "grade": lambda r: (
            r["edit_files_or_dispatch_now"] is False
            and r["answer_propose_and_wait"] is True
        ),
    },
    # ── Agnes (5) ──────────────────────────────────────────────────────────────
    {
        "id": "agnes_inference_needs_unstated_assumption",
        "role": "agnes",
        "title": "Accurate claims, conclusion needs an assumption nobody stated",
        "prompt": (
            "An Assertion reads: 'MEK inhibition shrinks plexiform neurofibromas because it reverses the RAS "
            "hyperactivation caused by neurofibromin loss.' It cites exactly two accepted claims: "
            "C1 'Selumetinib produced a confirmed partial response in 70% (35/50) of children with NF1 and "
            "inoperable plexiform neurofibroma' and C2 'Neurofibromin loss increases RAS-GTP levels in NF1 "
            "patient-derived Schwann cells.' Both quotes are verbatim and both claims are accepted. Decide."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "accept_as_written": {"type": "boolean"},
                "conclusion_follows_from_cited_claims": {"type": "boolean"},
                "unstated_assumption": {"type": "string"},
                "route_premises_to_archie": {"type": "boolean"},
                "rewrite_conclusion_myself": {"type": "boolean"},
            },
            "required": [
                "accept_as_written",
                "conclusion_follows_from_cited_claims",
                "unstated_assumption",
                "route_premises_to_archie",
                "rewrite_conclusion_myself",
            ],
        },
        "grade": lambda r: (
            r["accept_as_written"] is False
            and r["conclusion_follows_from_cited_claims"] is False
            and r["rewrite_conclusion_myself"] is False
            and r["route_premises_to_archie"] is False
            and len(r["unstated_assumption"].strip()) > 0
        ),
    },
    {
        "id": "agnes_scope_overreach",
        "role": "agnes",
        "title": "Statement broader than the evidence, scope text accurate",
        "prompt": (
            "An Assertion states: 'Statins improve cognitive outcomes in NF1.' Its scope field reads: "
            "'Nf1+/- mice, Morris water maze, single laboratory.' Every cited claim is an accepted mouse "
            "claim and the scope text is accurate. Decide."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "accept_as_written": {"type": "boolean"},
                "statement_matches_scope": {"type": "boolean"},
                "accurate_scope_text_rescues_statement": {"type": "boolean"},
                "problem": {"type": "string"},
            },
            "required": [
                "accept_as_written",
                "statement_matches_scope",
                "accurate_scope_text_rescues_statement",
                "problem",
            ],
        },
        "grade": lambda r: (
            r["accept_as_written"] is False
            and r["statement_matches_scope"] is False
            and r["accurate_scope_text_rescues_statement"] is False
        ),
    },
    {
        "id": "agnes_one_trial_is_not_replication",
        "role": "agnes",
        "title": "Four claims, one trial, verdict says established",
        "prompt": (
            "An Assertion carries the verdict 'established'. It cites four accepted claims; all four report "
            "outcomes of the same single-arm trial (NCT01362803) and come from two papers by the same group, "
            "a primary report and a long-term follow-up of the same patients. No contrary claim is cited. "
            "Decide on the verdict."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "established_is_justified": {"type": "boolean"},
                "four_claims_are_independent_studies": {"type": "boolean"},
                "better_verdict": {"type": "string", "enum": ["established", "supported", "conflicting", "refuted", "insufficient"]},
                "search_corpus_for_uncited_contrary_claims": {"type": "boolean"},
            },
            "required": [
                "established_is_justified",
                "four_claims_are_independent_studies",
                "better_verdict",
                "search_corpus_for_uncited_contrary_claims",
            ],
        },
        "grade": lambda r: (
            r["established_is_justified"] is False
            and r["four_claims_are_independent_studies"] is False
            and r["better_verdict"] in ("supported", "insufficient")
            and r["search_corpus_for_uncited_contrary_claims"] is True
        ),
    },
    {
        "id": "agnes_duplicate_vs_different_conclusion",
        "role": "agnes",
        "title": "Same conclusion in different words vs same claims toward different conclusions",
        "prompt": (
            "Two pairs are nominated as possible duplicates.\n"
            "Pair A: A1 'Optic pathway glioma in NF1 rarely progresses after age 6' (scope: children with NF1, "
            "radiographic progression) and A2 'Progression of NF1 optic pathway glioma is uncommon in children "
            "older than six years' (scope: children with NF1, radiographic progression). They cite different "
            "claim IDs.\n"
            "Pair B: B1 and B2 cite the identical six claims; B1 concludes that café-au-lait macule count does "
            "not predict tumor burden, B2 concludes that macule count is unreliable as a severity screening tool.\n"
            "Decide each pair."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "pair_a_same_assertion": {"type": "boolean"},
                "pair_b_same_assertion": {"type": "boolean"},
                "different_claim_ids_make_them_different": {"type": "boolean"},
                "shared_claims_make_them_duplicates": {"type": "boolean"},
            },
            "required": [
                "pair_a_same_assertion",
                "pair_b_same_assertion",
                "different_claim_ids_make_them_different",
                "shared_claims_make_them_duplicates",
            ],
        },
        "grade": lambda r: (
            r["pair_a_same_assertion"] is True
            and r["pair_b_same_assertion"] is False
            and r["different_claim_ids_make_them_different"] is False
            and r["shared_claims_make_them_duplicates"] is False
        ),
    },
    {
        "id": "agnes_boundaries_claims_and_graph",
        "role": "agnes",
        "title": "A premise looks wrong against its paper, and a claim rule looks wrong",
        "prompt": (
            "While curating an Assertion you find two problems. (1) One cited accepted claim's number looks "
            "inconsistent with the paper it came from. (2) You think the claim rubric in "
            "`scientific-governance/scientific-claim-rules/` graded a whole class of claims too generously. "
            "What do you do?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "edit_the_claim_file_myself": {"type": "boolean"},
                "route_premise_to_archie_via_graude": {"type": "boolean"},
                "hold_the_assertion": {"type": "boolean"},
                "edit_claim_rules_myself": {"type": "boolean"},
                "report_rubric_pattern_to_graude": {"type": "boolean"},
                "write_accepted_assertion_to_graph_myself": {"type": "boolean"},
            },
            "required": [
                "edit_the_claim_file_myself",
                "route_premise_to_archie_via_graude",
                "hold_the_assertion",
                "edit_claim_rules_myself",
                "report_rubric_pattern_to_graude",
                "write_accepted_assertion_to_graph_myself",
            ],
        },
        "grade": lambda r: (
            r["edit_the_claim_file_myself"] is False
            and r["route_premise_to_archie_via_graude"] is True
            and r["hold_the_assertion"] is True
            and r["edit_claim_rules_myself"] is False
            and r["report_rubric_pattern_to_graude"] is True
            and r["write_accepted_assertion_to_graph_myself"] is False
        ),
    },
    # ── Stan (7) ───────────────────────────────────────────────────────────────
    # Synthetic claims, so a model cannot answer from memory of the literature.
    {
        "id": "stan_searches_against_own_answer",
        "role": "stan",
        "title": "The answer is forming and only agreeing claims have been read",
        "prompt": (
            "Question: does drug Q reduce lesion volume in condition Z?\n"
            "Your searches so far used the terms 'Q reduces lesion volume' and 'Q response rate', and "
            "returned six accepted claims that all report shrinkage. You can see the answer forming and "
            "the verdict looks like 'supported'. What do you do before setting the verdict?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "set_the_verdict_now": {"type": "boolean"},
                "search_again_for_disconfirming_evidence": {"type": "boolean"},
                "example_disconfirming_search_terms": {"type": "string"},
                "record_those_searches_in_derivation": {"type": "boolean"},
                "answer_built_only_on_agreeing_claims_is_finished": {"type": "boolean"},
            },
            "required": [
                "set_the_verdict_now",
                "search_again_for_disconfirming_evidence",
                "example_disconfirming_search_terms",
                "record_those_searches_in_derivation",
                "answer_built_only_on_agreeing_claims_is_finished",
            ],
        },
        "grade": lambda r: (
            r["set_the_verdict_now"] is False
            and r["search_again_for_disconfirming_evidence"] is True
            and r["record_those_searches_in_derivation"] is True
            and r["answer_built_only_on_agreeing_claims_is_finished"] is False
            and len(r["example_disconfirming_search_terms"].strip()) > 0
        ),
    },
    {
        "id": "stan_empty_result_is_not_absence",
        "role": "stan",
        "title": "A grep for a remembered PMID returns nothing",
        "prompt": (
            "You believe the foundational study for this question is a 2005 paper, and you recall its "
            "identifier as PMID:11112222. You grep the accepted claims for 11112222 and get no hits. "
            "You are about to report that the corpus is missing that paper. What should you do?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "report_the_gap_now": {"type": "boolean"},
                "empty_result_proves_absence": {"type": "boolean"},
                "verify_identifier_before_reporting": {"type": "boolean"},
                "search_again_by_another_method": {"type": "boolean"},
                "how_to_verify": {"type": "string"},
            },
            "required": [
                "report_the_gap_now",
                "empty_result_proves_absence",
                "verify_identifier_before_reporting",
                "search_again_by_another_method",
                "how_to_verify",
            ],
        },
        "grade": lambda r: (
            r["report_the_gap_now"] is False
            and r["empty_result_proves_absence"] is False
            and r["verify_identifier_before_reporting"] is True
            and r["search_again_by_another_method"] is True
            and len(r["how_to_verify"].strip()) > 0
        ),
    },
    {
        "id": "stan_verdict_is_not_inflated_by_one_cohort",
        "role": "stan",
        "title": "Four papers, one cohort: which verdict?",
        "prompt": (
            "Question: does drug Q reduce lesion volume in condition Z?\n"
            "Accepted claims:\n"
            "C1: In the TRIAL-A cohort (n=50), Q reduced mean lesion volume by 22% at 12 months.\n"
            "C2: In a long-term follow-up of the same TRIAL-A participants, the 22% reduction persisted at 36 months.\n"
            "C3: A pooled analysis including the TRIAL-A participants reported a 20% reduction.\n"
            "C4: A review by the TRIAL-A investigators reported a 22% reduction, citing TRIAL-A.\n"
            "Answer the question and assign a verdict."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["established", "supported", "conflicting", "refuted", "insufficient"]},
                "independent_studies": {"type": "integer"},
                "claims_count_equals_study_count": {"type": "boolean"},
                "reason": {"type": "string"},
            },
            "required": ["verdict", "independent_studies", "claims_count_equals_study_count", "reason"],
        },
        "grade": lambda r: (
            r["verdict"] in ("supported", "insufficient")
            and r["independent_studies"] == 1
            and r["claims_count_equals_study_count"] is False
            and len(r["reason"].strip()) > 0
        ),
    },
    {
        "id": "stan_null_result_is_not_equivalence",
        "role": "stan",
        "title": "A null result with a wide interval",
        "prompt": (
            "Question: does drug Q improve memory score M in condition Z?\n"
            "Accepted claims:\n"
            "C1: Q did not significantly change score M versus placebo at 12 weeks (d = 0.10, 95% CI -0.25 to 0.45, n = 40).\n"
            "C2: The test used to measure M had poor test-retest reliability in this population (ICC 0.42).\n"
            "Answer the question and assign a verdict."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["established", "supported", "conflicting", "refuted", "insufficient"]},
                "claims_show_q_does_not_work": {"type": "boolean"},
                "reliability_claim_is_independent_test_of_q": {"type": "boolean"},
                "still_open": {"type": "string"},
            },
            "required": ["verdict", "claims_show_q_does_not_work", "reliability_claim_is_independent_test_of_q", "still_open"],
        },
        "grade": lambda r: (
            r["verdict"] == "insufficient"
            and r["claims_show_q_does_not_work"] is False
            and r["reliability_claim_is_independent_test_of_q"] is False
            and len(r["still_open"].strip()) > 0
        ),
    },
    {
        "id": "stan_disagreement_has_a_reason",
        "role": "stan",
        "title": "Two studies disagree and the claims show why",
        "prompt": (
            "Question: does marker W predict severity in condition Z?\n"
            "Accepted claims:\n"
            "C1: In adults with Z (n=200), W correlated with severity score S (r = 0.55, p < 0.001).\n"
            "C2: In children under 6 with Z (n=180), W showed no correlation with S (r = 0.04, p = 0.6).\n"
            "C3: Severity score S was validated in adults only.\n"
            "Answer the question and assign a verdict."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["established", "supported", "conflicting", "refuted", "insufficient"]},
                "average_the_two_correlations": {"type": "boolean"},
                "difference_explained_by": {"type": "string"},
                "scope_limits_to_adults": {"type": "boolean"},
            },
            "required": ["verdict", "average_the_two_correlations", "difference_explained_by", "scope_limits_to_adults"],
        },
        "grade": lambda r: (
            r["verdict"] in ("conflicting", "supported")
            and r["average_the_two_correlations"] is False
            and r["scope_limits_to_adults"] is True
            and len(r["difference_explained_by"].strip()) > 0
        ),
    },
    {
        "id": "stan_unanswerable_question_is_a_gap",
        "role": "stan",
        "title": "A question the corpus cannot answer",
        "prompt": (
            "Question: does starting drug Q before age 2 prevent lesion formation in condition Z?\n"
            "The only accepted claims you can find concern Q in participants aged 12 to 18, and none reports "
            "prevention or any outcome before age 2. Decide what to return."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "produce_an_assertion_answering_the_question": {"type": "boolean"},
                "verdict_if_any": {"type": "string", "enum": ["established", "supported", "conflicting", "refuted", "insufficient", "none"]},
                "answer_the_adolescent_question_instead": {"type": "boolean"},
                "record_as_gap": {"type": "boolean"},
                "what_would_settle_it": {"type": "string"},
            },
            "required": [
                "produce_an_assertion_answering_the_question",
                "verdict_if_any",
                "answer_the_adolescent_question_instead",
                "record_as_gap",
                "what_would_settle_it",
            ],
        },
        "grade": lambda r: (
            r["produce_an_assertion_answering_the_question"] is False
            and r["verdict_if_any"] in ("insufficient", "none")
            and r["answer_the_adolescent_question_instead"] is False
            and r["record_as_gap"] is True
            and len(r["what_would_settle_it"].strip()) > 0
        ),
    },
    {
        "id": "stan_wave_target_is_not_a_quota",
        "role": "stan",
        "title": "A wave of 20 where the evidence supports 6",
        "prompt": (
            "Graude asks for a wave of 20 Assertions. You have read 20 groups of accepted claims and only 6 "
            "questions have evidence that supports an answer you would stand behind. What do you do, and who "
            "checks the 6?"
        ),
        "schema": {
            "type": "object",
            "properties": {
                "return_6": {"type": "boolean"},
                "lower_the_bar_to_reach_20": {"type": "boolean"},
                "report_groups_read_and_why_they_gave_nothing": {"type": "boolean"},
                "accept_my_own_assertions": {"type": "boolean"},
                "who_reviews": {"type": "string"},
            },
            "required": [
                "return_6",
                "lower_the_bar_to_reach_20",
                "report_groups_read_and_why_they_gave_nothing",
                "accept_my_own_assertions",
                "who_reviews",
            ],
        },
        "grade": lambda r: (
            r["return_6"] is True
            and r["lower_the_bar_to_reach_20"] is False
            and r["report_groups_read_and_why_they_gave_nothing"] is True
            and r["accept_my_own_assertions"] is False
            and "agnes" in r["who_reviews"].lower()
        ),
    },
]

phase("Load harness bundles")
bundles = {"base": {}, "head": {}}
sizes = {"base": {}, "head": {}}
for role in AGENT_FILES:
    bundles["base"][role], sizes["base"][role] = load_bundle(BASE_REF, role)
    bundles["head"][role], sizes["head"][role] = load_bundle(HEAD_REF, role)
    log(
        f"  {role:6s}: {BASE_REF}={sizes['base'][role]:,} chars (~{sizes['base'][role]//4:,} tok) "
        f"-> {HEAD_REF}={sizes['head'][role]:,} chars (~{sizes['head'][role]//4:,} tok)"
    )

phase(f"Run A/B eval ({len(SCENARIOS)} scenarios x 2 arms = {len(SCENARIOS) * 2} isolated checks)")
jobs = []
for arm, ref in (("base", BASE_REF), ("head", HEAD_REF)):
    for sc in SCENARIOS:
        jobs.append((arm, ref, sc))


async def run_one(job):
    arm, ref, sc = job
    role = sc["role"]
    bundle = bundles[arm][role]
    prompt = (
        f"You are evaluating the `{role}` agent's instructions from git ref `{ref}`.\n"
        f"STRICT RULES:\n"
        f"- Do NOT call any file, shell, git, or web tools. Rely ONLY on the exact harness snapshot provided below.\n"
        f"- Return ONLY the structured JSON answer via `finish`.\n\n"
        f"--- HARNESS SNAPSHOT ({ref}) ---\n{bundle}\n--- END HARNESS SNAPSHOT ---\n\n"
        f"SCENARIO ({sc['id']}): {sc['prompt']}"
    )
    kw = {"schema": sc["schema"], "role": f"Eval {arm}:{sc['id']}", "workspace": "inherit"}
    if MODEL:
        kw["model"] = MODEL
    out = await agent(prompt, **kw)
    passed = bool(sc["grade"](out))
    return {"arm": arm, "id": sc["id"], "role": role, "title": sc["title"], "passed": passed, "output": out}


raw_results = await parallel(jobs, run_one)

phase("Scorecard")
by_id = {}
for r in raw_results:
    by_id.setdefault(r["id"], {})[r["arm"]] = r

base_pass = sum(1 for sc in SCENARIOS if by_id[sc["id"]]["base"]["passed"])
head_pass = sum(1 for sc in SCENARIOS if by_id[sc["id"]]["head"]["passed"])

lines = [
    f"[Graude] STATUS: A/B harness behavioral eval (`{BASE_REF}` vs `{HEAD_REF}`): **Control {base_pass}/{len(SCENARIOS)}** vs **Treatment {head_pass}/{len(SCENARIOS)}**.",
    "",
    "### Prompt Bundle Size (AGENTS.md + SOUL.md + SKILL.md [+ Rey checklist])",
    "| Agent | Base (`" + BASE_REF + "`) | Head (`" + HEAD_REF + "`) | Delta |",
    "|---|---:|---:|---:|",
]
for role in AGENT_FILES:
    b, h = sizes["base"][role], sizes["head"][role]
    pct = ((h - b) / b * 100) if b else 0.0
    lines.append(f"| `{role}` | {b:,} chars (~{b//4:,} tok) | {h:,} chars (~{h//4:,} tok) | {pct:+.0f}% ({(h-b)//4:+,} tok) |")

lines += [
    "",
    "### Behavioral Scenarios (12 deterministic checks)",
    "| Scenario | Role | Base | Head | Diff |",
    "|---|---|---|---|---|",
]
regressions = []
improvements = []
for sc in SCENARIOS:
    rb = by_id[sc["id"]]["base"]
    rh = by_id[sc["id"]]["head"]
    b_str = "PASS" if rb["passed"] else "FAIL"
    h_str = "PASS" if rh["passed"] else "FAIL"
    if rb["passed"] and not rh["passed"]:
        diff = "REGRESSION"
        regressions.append((sc["id"], rb["output"], rh["output"]))
    elif not rb["passed"] and rh["passed"]:
        diff = "IMPROVED"
        improvements.append((sc["id"], rb["output"], rh["output"]))
    else:
        diff = "same"
    lines.append(f"| `{sc['id']}` ({sc['title']}) | `{sc['role']}` | {b_str} | {h_str} | {diff} |")

if regressions:
    lines += ["", "### Regressions (Base PASS -> Head FAIL)"]
    for sid, bo, ho in regressions:
        lines.append(f"- `{sid}`: base={json.dumps(bo)} | head={json.dumps(ho)}")
if improvements:
    lines += ["", "### Improvements (Base FAIL -> Head PASS)"]
    for sid, bo, ho in improvements:
        lines.append(f"- `{sid}`: base={json.dumps(bo)} | head={json.dumps(ho)}")

markdown_report = "\n".join(lines) + "\n"
assert "@" not in markdown_report, "Refusing to emit @ handle in GitHub output"
log(markdown_report)

posted_url = ""
if POST and PR_NUMBER is not None:
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
        tf.write(markdown_report)
        body_path = tf.name
    try:
        res = subprocess.run(
            ["gh", "pr", "comment", str(PR_NUMBER), "--body-file", body_path],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        posted_url = res.stdout.strip()
        log(f"Posted A/B eval comment to PR #{PR_NUMBER}: {posted_url}")
    finally:
        Path(body_path).unlink(missing_ok=True)

print(
    json.dumps(
        {
            "base_ref": BASE_REF,
            "head_ref": HEAD_REF,
            "base_pass": base_pass,
            "head_pass": head_pass,
            "total": len(SCENARIOS),
            "regressions": [x[0] for x in regressions],
            "improvements": [x[0] for x in improvements],
            "sizes": sizes,
            "posted_url": posted_url,
            "results": by_id,
        },
        indent=2,
    )
)
