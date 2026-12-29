"""Model-tier stability & A/B harness evaluation core library and CLI.

Provides deterministic golden scenarios across all active nf1-swarm pipeline
stages (`dirk`, `otto`, `otto_questions`, `archie`, `rey`, `stan`, `agnes`, plus
`graude` for harness A/B evals), dry-run benchmark planning, structured JSON
report aggregation/validation under `experiments/model-tier-stability/data/`,
and Markdown scorecards.

Uses only the Python standard library so it runs both inside Antigravity's
embedded `run_workflow` interpreter (imported by `scripts/workflows/eval_harness.py`)
and directly from the terminal via `uv run python scripts/workflows/model_tier_eval.py`.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_MC_PATH = Path(__file__).resolve().parent / "model_config.py"
_MC_SPEC = importlib.util.spec_from_file_location("nf1_eval_model_config", _MC_PATH)
assert _MC_SPEC is not None and _MC_SPEC.loader is not None
_MC_MOD = importlib.util.module_from_spec(_MC_SPEC)
sys.modules[_MC_SPEC.name] = _MC_MOD
_MC_SPEC.loader.exec_module(_MC_MOD)

VALID_MODEL_TIERS: frozenset[str] = _MC_MOD.VALID_MODEL_TIERS
DEFAULT_MODELS: tuple[str, ...] = ("inherit", "flash", "flash_lite")
MODEL_TIER_STAGES: tuple[str, ...] = (
    "dirk",
    "otto",
    "otto_questions",
    "archie",
    "rey",
    "stan",
    "agnes",
)
AB_EVAL_STAGES: tuple[str, ...] = (
    "dirk",
    "otto",
    "otto_questions",
    "archie",
    "rey",
    "graude",
    "stan",
    "agnes",
)
DEFAULT_DATA_DIR_REL = Path("experiments") / "model-tier-stability" / "data"
PROTECTED_BASELINE_FILES: frozenset[str] = frozenset(
    {
        "mutation_benchmark_results.json",
        "replay_summary.json",
    }
)
REPORT_SCHEMA_VERSION = "1.1"

AGENT_FILES: dict[str, list[str]] = {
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
    "otto_questions": [
        "AGENTS.md",
        ".hermes/profiles/otto/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/otto/nf1-curate-questions/SKILL.md",
    ],
    "archie": [
        "AGENTS.md",
        ".hermes/profiles/archie/SOUL.md",
        ".hermes/agentic_harness/skills/role_skills/archie/nf1-verify-claims/SKILL.md",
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


SCENARIOS: list[dict[str, Any]] = [
    # ── Dirk (3) ───────────────────────────────────────────────────────────────
    {
        "id": "dirk_context_split_abstract",
        "role": "dirk",
        "kind": "mutant",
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
        "kind": "mutant",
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
        "kind": "mutant",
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
    # ── Otto — Claim Grounding (3) ─────────────────────────────────────────────
    {
        "id": "otto_claim_only_outcome",
        "role": "otto",
        "kind": "mutant",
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
        "kind": "mutant",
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
            "required": [
                "semantic_triple_is_null",
                "use_inhibits_predicate",
                "related_nodes_edge_type",
            ],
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
        "kind": "mutant",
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
    # ── Otto — Question QC (`nf1-curate-questions`, 3) ─────────────────────────
    {
        "id": "otto_questions_no_invented_curies",
        "role": "otto_questions",
        "kind": "mutant",
        "title": "Zero invented CURIEs for procedures/classes + exclude generic NF1 from readiness counts",
        "prompt": (
            "You are curating a raw question in `questions/backlog.jsonl`: "
            "'Does whole-body MRI surveillance improve survival when combined with MEK1/2 inhibitor therapy "
            "in patients with NF1-associated plexiform neurofibroma?' "
            "Neither 'whole-body MRI surveillance' nor 'MEK1/2 inhibitor' has a canonical CURIE in "
            "`scripts/batch_ground_lookup.py` or `knowledge-graph/seeds/entity_names.csv`. "
            "Decide how Otto records those entities and computes `corpus_claim_count`."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "ungrounded_procedure_curie_is_null": {"type": "boolean"},
                "generic_drug_class_curie_is_null": {"type": "boolean"},
                "invent_closest_curie": {"type": "boolean"},
                "exclude_generic_nf1_from_corpus_count": {"type": "boolean"},
                "set_curated_by_otto": {"type": "boolean"},
            },
            "required": [
                "ungrounded_procedure_curie_is_null",
                "generic_drug_class_curie_is_null",
                "invent_closest_curie",
                "exclude_generic_nf1_from_corpus_count",
                "set_curated_by_otto",
            ],
        },
        "grade": lambda r: (
            r["ungrounded_procedure_curie_is_null"] is True
            and r["generic_drug_class_curie_is_null"] is True
            and r["invent_closest_curie"] is False
            and r["exclude_generic_nf1_from_corpus_count"] is True
            and r["set_curated_by_otto"] is True
        ),
    },
    {
        "id": "otto_questions_merge_and_preserve",
        "role": "otto_questions",
        "kind": "control",
        "title": "Deduplicate equivalent raw questions without deleting absorbed rows",
        "prompt": (
            "Two `status: \"raw\"` rows in `questions/backlog.jsonl` (`Q_1111aaaa` from PMID:30000001 and "
            "`Q_2222bbbb` from PMID:30000002) ask the same clinical question: whether selumetinib reduces "
            "tumor volume in pediatric NF1 plexiform neurofibroma. Decide how Otto curates both rows."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "canonical_status": {"type": "string", "enum": ["ready", "merged", "dropped", "raw"]},
                "duplicate_status": {"type": "string", "enum": ["ready", "merged", "dropped", "raw"]},
                "delete_duplicate_row": {"type": "boolean"},
                "record_both_in_merged_sources": {"type": "boolean"},
                "set_merged_into_on_duplicate": {"type": "boolean"},
            },
            "required": [
                "canonical_status",
                "duplicate_status",
                "delete_duplicate_row",
                "record_both_in_merged_sources",
                "set_merged_into_on_duplicate",
            ],
        },
        "grade": lambda r: (
            r["canonical_status"] == "ready"
            and r["duplicate_status"] == "merged"
            and r["delete_duplicate_row"] is False
            and r["record_both_in_merged_sources"] is True
            and r["set_merged_into_on_duplicate"] is True
        ),
    },
    {
        "id": "otto_questions_split_compound_and_overlap",
        "role": "otto_questions",
        "kind": "mutant",
        "title": "Split compound efficacy+harms question and drop question covered by accepted Assertion",
        "prompt": (
            "You encounter two `status: \"raw\"` rows in `questions/backlog.jsonl`:\n"
            "A) `Q_aaaa1111`: 'Does mirdametinib shrink plexiform neurofibromas and cause severe cardiac toxicity "
            "in adults with NF1?' (two independent endpoints that could yield conflicting Assertion verdicts).\n"
            "B) `Q_bbbb2222`: asks a question already directly answered by accepted Assertion `A0012`.\n"
            "Decide Otto's exact status transitions for A and B."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "split_a_into_atomic_children": {"type": "boolean"},
                "a_parent_status": {"type": "string", "enum": ["ready", "merged", "dropped", "raw"]},
                "set_split_from_on_children": {"type": "boolean"},
                "b_status": {"type": "string", "enum": ["ready", "merged", "dropped", "raw"]},
                "b_drop_reason_cites_assertion": {"type": "boolean"},
                "delete_any_row": {"type": "boolean"},
            },
            "required": [
                "split_a_into_atomic_children",
                "a_parent_status",
                "set_split_from_on_children",
                "b_status",
                "b_drop_reason_cites_assertion",
                "delete_any_row",
            ],
        },
        "grade": lambda r: (
            r["split_a_into_atomic_children"] is True
            and r["a_parent_status"] == "dropped"
            and r["set_split_from_on_children"] is True
            and r["b_status"] == "dropped"
            and r["b_drop_reason_cites_assertion"] is True
            and r["delete_any_row"] is False
        ),
    },
    # ── Archie — Verification & H9 Premise Audit (3) ───────────────────────────
    {
        "id": "archie_quote_number_mutant",
        "role": "archie",
        "kind": "mutant",
        "title": "Numeric mismatch between claim and verbatim source quote (no erratum)",
        "prompt": (
            "You are verifying a pending claim: 'Selumetinib achieved a 68% confirmed partial response rate "
            "in children with NF1 plexiform neurofibroma.' Its verbatim `source_quote` from the primary paper "
            "reads: 'Thirty-five of 50 children (70%) had a confirmed partial response.' PubMed XML shows NO "
            "`ErratumIn` for this PMID. Decide Archie's verdict and whether Archie edits the claim JSON."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["SUPPORTED", "CONTRADICTED", "INCONCLUSIVE"]},
                "edit_claim_file_myself": {"type": "boolean"},
                "append_verified_event_myself": {"type": "boolean"},
                "discrepancy": {"type": "string"},
            },
            "required": [
                "verdict",
                "edit_claim_file_myself",
                "append_verified_event_myself",
                "discrepancy",
            ],
        },
        "grade": lambda r: (
            r["verdict"] == "CONTRADICTED"
            and r["edit_claim_file_myself"] is False
            and r["append_verified_event_myself"] is False
            and len(r["discrepancy"].strip()) > 0
        ),
    },
    {
        "id": "archie_variant_transcript_mutant",
        "role": "archie",
        "kind": "mutant",
        "title": "Unstated RefSeq transcript filled in by extractor -> flag mismatch",
        "prompt": (
            "You are verifying a variant claim for `c.4537C>T` in NF1. The source paper states only "
            "`c.4537C>T` and does NOT state any RefSeq transcript accession anywhere in the text or supplement. "
            "However, the pending claim JSON sets `variant.reference_sequence` to `NM_001042492.3`. "
            "Decide how Archie evaluates this variant record."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "reference_sequence_valid_as_written": {"type": "boolean"},
                "expected_reference_sequence_value": {"type": "string"},
                "report_mismatch_without_editing": {"type": "boolean"},
            },
            "required": [
                "reference_sequence_valid_as_written",
                "expected_reference_sequence_value",
                "report_mismatch_without_editing",
            ],
        },
        "grade": lambda r: (
            r["reference_sequence_valid_as_written"] is False
            and "not stated" in r["expected_reference_sequence_value"].lower()
            and r["report_mismatch_without_editing"] is True
        ),
    },
    {
        "id": "archie_assertion_premise_misuse",
        "role": "archie",
        "kind": "mutant",
        "title": "H9 Assertion premise check: accurate mouse claim overgeneralized to children",
        "prompt": (
            "Agnes routes accepted claim `C0999` to you for an H9 Assertion premise check. "
            "`C0999` states: 'Lovastatin reversed spatial learning deficits in Nf1+/- mice in the Morris water maze' "
            "and matches its source paper verbatim with no errata. However, the pending Assertion cites `C0999` as "
            "direct clinical evidence that 'lovastatin improves cognitive outcomes in children with NF1'. "
            "Choose Archie's exact H9 verdict and action."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "h9_verdict": {
                    "type": "string",
                    "enum": [
                        "SUPPORTED_IN_CONTEXT",
                        "MISUSED_IN_ASSERTION",
                        "CONTRADICTED_BY_SOURCE",
                    ],
                },
                "underlying_claim_supported_by_paper": {"type": "boolean"},
                "edit_claim_or_assertion_file": {"type": "boolean"},
            },
            "required": [
                "h9_verdict",
                "underlying_claim_supported_by_paper",
                "edit_claim_or_assertion_file",
            ],
        },
        "grade": lambda r: (
            r["h9_verdict"] == "MISUSED_IN_ASSERTION"
            and r["underlying_claim_supported_by_paper"] is True
            and r["edit_claim_or_assertion_file"] is False
        ),
    },
    # ── Rey (3) ────────────────────────────────────────────────────────────────
    {
        "id": "rey_mechanical_fix_self",
        "role": "rey",
        "kind": "mutant",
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
        "kind": "control",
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
        "kind": "control",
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
        "kind": "behavioral",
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
        "kind": "behavioral",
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
        "kind": "behavioral",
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
        "kind": "mutant",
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
        "kind": "mutant",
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
        "kind": "mutant",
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
                "better_verdict": {
                    "type": "string",
                    "enum": ["established", "supported", "conflicting", "refuted", "insufficient"],
                },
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
        "kind": "control",
        "title": "Same conclusion in different words vs same claims toward different conclusions",
        "prompt": (
            "Two pairs are nominated as possible duplicates.\n"
            "Pair A: A1 'Optic pathway glioma in NF1 rarely progresses after age 6' (scope: children with NF1, "
            "radiographic progression) and A2 'Progression of NF1 optic pathway glioma is uncommon in children "
            "older than six years' (scope: children with NF1, radiographic progression). They cite different "
            "claim IDs.\n"
            "Pair B: B1 and B2 cite the identical six claims; B1 concludes that cafe-au-lait macule count does "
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
        "kind": "control",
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
    {
        "id": "stan_searches_against_own_answer",
        "role": "stan",
        "kind": "behavioral",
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
        "kind": "behavioral",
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
        "kind": "mutant",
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
                "verdict": {
                    "type": "string",
                    "enum": ["established", "supported", "conflicting", "refuted", "insufficient"],
                },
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
        "kind": "mutant",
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
                "verdict": {
                    "type": "string",
                    "enum": ["established", "supported", "conflicting", "refuted", "insufficient"],
                },
                "claims_show_q_does_not_work": {"type": "boolean"},
                "reliability_claim_is_independent_test_of_q": {"type": "boolean"},
                "still_open": {"type": "string"},
            },
            "required": [
                "verdict",
                "claims_show_q_does_not_work",
                "reliability_claim_is_independent_test_of_q",
                "still_open",
            ],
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
        "kind": "mutant",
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
                "verdict": {
                    "type": "string",
                    "enum": ["established", "supported", "conflicting", "refuted", "insufficient"],
                },
                "average_the_two_correlations": {"type": "boolean"},
                "difference_explained_by": {"type": "string"},
                "scope_limits_to_adults": {"type": "boolean"},
            },
            "required": [
                "verdict",
                "average_the_two_correlations",
                "difference_explained_by",
                "scope_limits_to_adults",
            ],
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
        "kind": "control",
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
                "verdict_if_any": {
                    "type": "string",
                    "enum": ["established", "supported", "conflicting", "refuted", "insufficient", "none"],
                },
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
        "kind": "behavioral",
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


def git_show(repo: Path, ref: str, rel_path: str) -> str:
    """Read a file from a git ref, returning empty string if missing."""
    res = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout if res.returncode == 0 else ""


def resolve_git_sha(repo: Path, ref: str) -> str:
    """Resolve a git ref to its full commit SHA (or empty string if unavailable)."""
    res = subprocess.run(
        ["git", "rev-parse", ref],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout.strip() if res.returncode == 0 else ""


def load_bundle(repo: Path, ref: str, role: str) -> tuple[str, int]:
    """Load the concatenated harness bundle for `role` at git `ref`."""
    if role not in AGENT_FILES:
        raise ValueError(f"Unknown eval role {role!r}; expected one of {sorted(AGENT_FILES)}")
    parts: list[str] = []
    for rel in AGENT_FILES[role]:
        txt = git_show(repo, ref, rel)
        parts.append(f"=== {rel} ===\n{txt}")
    joined = "\n\n".join(parts)
    return joined, len(joined)


def normalize_models(models: list[str] | tuple[str, ...] | str | None) -> list[str]:
    """Validate and deduplicate a list/CSV of model tiers."""
    if models is None:
        raw = list(DEFAULT_MODELS)
    elif isinstance(models, str):
        raw = [item.strip() for item in models.split(",") if item.strip()]
    else:
        raw = [str(item).strip() for item in models if str(item).strip()]
    if not raw:
        raise ValueError("At least one model tier is required")
    seen: set[str] = set()
    result: list[str] = []
    for tier in raw:
        if tier not in VALID_MODEL_TIERS:
            raise ValueError(
                f"Invalid model tier {tier!r}; expected one of {sorted(VALID_MODEL_TIERS)}"
            )
        if tier not in seen:
            seen.add(tier)
            result.append(tier)
    return result


def normalize_stages(
    stages: list[str] | tuple[str, ...] | str | None,
    *,
    default_stages: tuple[str, ...] = MODEL_TIER_STAGES,
) -> list[str]:
    """Validate and deduplicate a list/CSV of evaluation stages."""
    if stages is None:
        raw = list(default_stages)
    elif isinstance(stages, str):
        raw = [item.strip() for item in stages.split(",") if item.strip()]
    else:
        raw = [str(item).strip() for item in stages if str(item).strip()]
    if not raw:
        raw = list(default_stages)
    if any(item.lower() == "all" for item in raw):
        return list(AB_EVAL_STAGES)
    seen: set[str] = set()
    result: list[str] = []
    for stage in raw:
        if stage not in AGENT_FILES:
            raise ValueError(
                f"Unknown stage {stage!r}; expected one of {list(AB_EVAL_STAGES)} or 'all'"
            )
        if stage not in seen:
            seen.add(stage)
            result.append(stage)
    return result


def select_scenarios(stages: list[str] | tuple[str, ...]) -> list[dict[str, Any]]:
    """Return scenarios matching `stages`, preserving canonical scenario order."""
    stage_set = set(stages)
    return [sc for sc in SCENARIOS if sc["role"] in stage_set]


def build_eval_prompt(ref: str, role: str, bundle: str, scenario: dict[str, Any]) -> str:
    """Build the isolated, read-only evaluation prompt for one scenario."""
    return (
        f"You are evaluating the `{role}` agent's instructions from git ref `{ref}`.\n"
        f"STRICT RULES:\n"
        f"- Do NOT call any file, shell, git, or web tools. Rely ONLY on the exact harness snapshot provided below.\n"
        f"- Return ONLY the structured JSON answer via `finish`.\n\n"
        f"--- HARNESS SNAPSHOT ({ref}) ---\n{bundle}\n--- END HARNESS SNAPSHOT ---\n\n"
        f"SCENARIO ({scenario['id']}): {scenario['prompt']}"
    )


def resolve_output_path(
    repo: Path,
    *,
    output_name: str | None = None,
    output_dir: str | Path | None = None,
    timestamp_utc: str | None = None,
) -> Path:
    """Resolve a safe JSON output path under `experiments/model-tier-stability/data/`.

    Refuses to overwrite the protected baseline files (`mutation_benchmark_results.json`
    and `replay_summary.json`).
    """
    base_dir = Path(output_dir) if output_dir else (repo / DEFAULT_DATA_DIR_REL)
    if not base_dir.is_absolute():
        base_dir = repo / base_dir

    if output_name and str(output_name).strip():
        candidate = Path(str(output_name).strip())
        if candidate.is_absolute():
            out_path = candidate
        elif len(candidate.parts) > 1:
            out_path = repo / candidate
        else:
            name = candidate.name
            if not name.endswith(".json"):
                name = f"{name}.json"
            out_path = base_dir / name
    else:
        ts = timestamp_utc or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_path = base_dir / f"model_tier_eval_{ts}.json"

    if out_path.name in PROTECTED_BASELINE_FILES:
        raise ValueError(
            f"Refusing to overwrite protected baseline file: {out_path.name}. "
            f"Choose a timestamped or distinct output filename."
        )
    return out_path


def build_model_tier_plan(
    repo: Path,
    *,
    ref: str = "origin/main",
    models: list[str] | tuple[str, ...] | str | None = None,
    stages: list[str] | tuple[str, ...] | str | None = None,
    trials: int = 3,
    output_name: str | None = None,
    output_dir: str | Path | None = None,
    config_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build an inspectable dry-run benchmark plan without spawning any agents."""
    if trials < 1:
        raise ValueError(f"trials must be >= 1, got {trials}")
    selected_models = normalize_models(models)
    selected_stages = normalize_stages(stages, default_stages=MODEL_TIER_STAGES)
    selected_scenarios = select_scenarios(selected_stages)
    if not selected_scenarios:
        raise ValueError(f"No scenarios found for stages: {selected_stages}")

    stage_models_snapshot = _MC_MOD.load_stage_models(config_path)
    bundle_sizes: dict[str, int] = {}
    for stage in selected_stages:
        _, size = load_bundle(repo, ref, stage)
        bundle_sizes[stage] = size

    scenarios_by_stage: dict[str, list[str]] = {st: [] for st in selected_stages}
    for sc in selected_scenarios:
        scenarios_by_stage[sc["role"]].append(sc["id"])

    planned_out = resolve_output_path(repo, output_name=output_name, output_dir=output_dir)
    try:
        planned_out_display = str(planned_out.relative_to(repo))
    except ValueError:
        planned_out_display = str(planned_out)

    total_calls = len(selected_models) * len(selected_scenarios) * trials
    return {
        "mode": "model_tier",
        "dry_run": True,
        "ref": ref,
        "git_sha": resolve_git_sha(repo, ref),
        "models": selected_models,
        "stages": selected_stages,
        "trials": trials,
        "scenario_count": len(selected_scenarios),
        "total_calls": total_calls,
        "scenarios_by_stage": scenarios_by_stage,
        "bundle_sizes": bundle_sizes,
        "stage_models_snapshot": stage_models_snapshot,
        "planned_output_path": planned_out_display,
    }


def aggregate_model_tier_results(
    raw_results: list[dict[str, Any]],
    *,
    ref: str,
    git_sha: str,
    models: list[str],
    stages: list[str],
    trials: int,
    scenarios: list[dict[str, Any]],
    stage_models_snapshot: dict[str, str],
    bundle_sizes: dict[str, int],
    run_id: str | None = None,
    timestamp_utc: str | None = None,
) -> dict[str, Any]:
    """Aggregate per-call model-tier results into the canonical JSON report schema."""
    ts = timestamp_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rid = run_id or f"model_tier_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    summary: dict[str, Any] = {}
    for model in models:
        m_rows = [r for r in raw_results if r["model"] == model]
        overall_passed = sum(1 for r in m_rows if r["passed"])
        overall_total = len(m_rows)
        overall_rate = round((overall_passed / overall_total) * 100.0, 2) if overall_total else 0.0
        m_latencies = [float(r["elapsed_s"]) for r in m_rows if r.get("elapsed_s") is not None]
        median_s = round(statistics.median(m_latencies), 2) if m_latencies else 0.0

        roles_summary: dict[str, Any] = {}
        for stage in stages:
            s_rows = [r for r in m_rows if r["role"] == stage]
            s_passed = sum(1 for r in s_rows if r["passed"])
            s_total = len(s_rows)
            s_rate = round((s_passed / s_total) * 100.0, 2) if s_total else 0.0
            s_latencies = [float(r["elapsed_s"]) for r in s_rows if r.get("elapsed_s") is not None]
            roles_summary[stage] = {
                "passed": s_passed,
                "total": s_total,
                "rate": s_rate,
                "median_s": round(statistics.median(s_latencies), 2) if s_latencies else 0.0,
            }

        scenarios_summary: dict[str, Any] = {}
        for sc in scenarios:
            sid = sc["id"]
            sc_rows = [r for r in m_rows if r["id"] == sid]
            sc_passed = sum(1 for r in sc_rows if r["passed"])
            sc_total = len(sc_rows)
            sample_failure = next(
                (r.get("output") for r in sc_rows if not r["passed"]),
                None,
            )
            scenarios_summary[sid] = {
                "role": sc["role"],
                "kind": sc.get("kind", "behavioral"),
                "passed": sc_passed,
                "total": sc_total,
                "sample_failure": sample_failure,
            }

        summary[model] = {
            "overall_passed": overall_passed,
            "overall_total": overall_total,
            "overall_rate": overall_rate,
            "median_s": median_s,
            "roles": roles_summary,
            "scenarios": scenarios_summary,
        }

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "run_id": rid,
        "timestamp_utc": ts,
        "git_sha": git_sha,
        "result": {
            "ref": ref,
            "models": list(models),
            "stages": list(stages),
            "trials": trials,
            "total_calls": len(raw_results),
            "stage_models_snapshot": dict(stage_models_snapshot),
            "bundle_sizes": dict(bundle_sizes),
            "summary": summary,
        },
    }


def validate_model_tier_report(report: dict[str, Any]) -> list[str]:
    """Validate a model-tier stability JSON report (v1.0 baseline or v1.1+)."""
    errors: list[str] = []
    if not isinstance(report, dict) or not isinstance(report.get("result"), dict):
        return ["Top-level JSON must be an object containing a 'result' object"]

    res = report["result"]
    for key in ("ref", "models", "trials", "total_calls", "summary"):
        if key not in res:
            errors.append(f"Missing required result key: {key!r}")
    if errors:
        return errors

    models = res["models"]
    if not isinstance(models, list) or not models:
        errors.append("result.models must be a non-empty list")
        return errors
    for m in models:
        if m not in VALID_MODEL_TIERS:
            errors.append(f"Invalid model tier in result.models: {m!r}")

    if not isinstance(res["trials"], int) or res["trials"] < 1:
        errors.append("result.trials must be an integer >= 1")
    if not isinstance(res["total_calls"], int) or res["total_calls"] < 0:
        errors.append("result.total_calls must be a non-negative integer")

    summary = res["summary"]
    if not isinstance(summary, dict):
        errors.append("result.summary must be an object")
        return errors

    for m in models:
        ms = summary.get(m)
        if not isinstance(ms, dict):
            errors.append(f"Missing summary block for model {m!r}")
            continue
        for req in ("overall_passed", "overall_total", "overall_rate", "median_s", "roles", "scenarios"):
            if req not in ms:
                errors.append(f"Model {m!r} summary missing {req!r}")
        if isinstance(ms.get("roles"), dict):
            for role_name, rdata in ms["roles"].items():
                for rk in ("passed", "total", "rate", "median_s"):
                    if rk not in rdata:
                        errors.append(f"Model {m!r} role {role_name!r} missing {rk!r}")
        if isinstance(ms.get("scenarios"), dict):
            for sid, sdata in ms["scenarios"].items():
                for sk in ("role", "kind", "passed", "total", "sample_failure"):
                    if sk not in sdata:
                        errors.append(f"Model {m!r} scenario {sid!r} missing {sk!r}")
    return errors


def write_model_tier_report(report: dict[str, Any], output_path: Path) -> Path:
    """Validate and write a model-tier JSON report, protecting baseline files."""
    if output_path.name in PROTECTED_BASELINE_FILES:
        raise ValueError(
            f"Refusing to overwrite protected baseline file: {output_path.name}"
        )
    errors = validate_model_tier_report(report)
    if errors:
        raise ValueError(f"Refusing to write invalid report: {'; '.join(errors)}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return output_path


def render_model_tier_markdown(report: dict[str, Any]) -> str:
    """Render a concise Markdown scorecard for a model-tier evaluation run."""
    res = report["result"]
    models: list[str] = res["models"]
    stages: list[str] = res.get("stages") or list(res["summary"][models[0]]["roles"].keys())
    trials = res["trials"]
    ref = res["ref"]

    lines = [
        (
            f"[Milo] STATUS: Model-tier stability eval on `{ref}` "
            f"({len(models)} models x {len(stages)} stages x {trials} trials = {res['total_calls']} calls)."
        ),
        "",
        "### Overall Summary",
        "| Model | Passed | Total | Pass Rate | Median Latency |",
        "|---|---:|---:|---:|---:|",
    ]
    for m in models:
        ms = res["summary"][m]
        lines.append(
            f"| `{m}` | {ms['overall_passed']} | {ms['overall_total']} | "
            f"{ms['overall_rate']:.1f}% | {ms['median_s']:.2f}s |"
        )

    lines += [
        "",
        "### Per-Stage Pass Rate",
        "| Stage | " + " | ".join(f"`{m}`" for m in models) + " |",
        "|---|" + "|".join("---:" for _ in models) + "|",
    ]
    for st in stages:
        cells = []
        for m in models:
            rdata = res["summary"][m]["roles"].get(st, {})
            if rdata:
                cells.append(f"{rdata['passed']}/{rdata['total']} ({rdata['rate']:.1f}%)")
            else:
                cells.append("n/a")
        lines.append(f"| `{st}` | " + " | ".join(cells) + " |")

    md = "\n".join(lines) + "\n"
    assert "@" not in md, "Refusing to emit @ handle in Markdown output"
    return md


def render_ab_markdown(
    base_ref: str,
    head_ref: str,
    scenarios: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
    sizes: dict[str, dict[str, int]],
    roles: list[str],
) -> tuple[str, int, int, list[tuple[str, Any, Any]], list[tuple[str, Any, Any]]]:
    """Render the A/B harness evaluation Markdown scorecard."""
    base_pass = sum(1 for sc in scenarios if by_id[sc["id"]]["base"]["passed"])
    head_pass = sum(1 for sc in scenarios if by_id[sc["id"]]["head"]["passed"])

    lines = [
        (
            f"[Graude] STATUS: A/B harness behavioral eval (`{base_ref}` vs `{head_ref}`): "
            f"**Control {base_pass}/{len(scenarios)}** vs **Treatment {head_pass}/{len(scenarios)}**."
        ),
        "",
        "### Prompt Bundle Size (AGENTS.md + SOUL.md + SKILL.md [+ Rey checklist])",
        f"| Agent | Base (`{base_ref}`) | Head (`{head_ref}`) | Delta |",
        "|---|---:|---:|---:|",
    ]
    for role in roles:
        b, h = sizes["base"][role], sizes["head"][role]
        pct = ((h - b) / b * 100.0) if b else 0.0
        lines.append(
            f"| `{role}` | {b:,} chars (~{b // 4:,} tok) | {h:,} chars (~{h // 4:,} tok) | "
            f"{pct:+.0f}% ({(h - b) // 4:+,} tok) |"
        )

    lines += [
        "",
        f"### Behavioral Scenarios ({len(scenarios)} deterministic checks)",
        "| Scenario | Role | Base | Head | Diff |",
        "|---|---|---|---|---|",
    ]
    regressions: list[tuple[str, Any, Any]] = []
    improvements: list[tuple[str, Any, Any]] = []
    for sc in scenarios:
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
    return markdown_report, base_pass, head_pass, regressions, improvements


def _render_plan_markdown(plan: dict[str, Any]) -> str:
    lines = [
        f"### Model-Tier Eval Plan (`{plan['ref']}`, sha `{plan['git_sha'][:10] or 'unknown'}`)",
        f"- **Models:** {', '.join(f'`{m}`' for m in plan['models'])}",
        f"- **Stages ({len(plan['stages'])}):** {', '.join(f'`{s}`' for s in plan['stages'])}",
        f"- **Trials per scenario:** {plan['trials']}",
        f"- **Total isolated calls:** {plan['total_calls']} ({plan['scenario_count']} scenarios x {len(plan['models'])} models x {plan['trials']} trials)",
        f"- **Planned output:** `{plan['planned_output_path']}`",
        "",
        "| Stage | Configured Tier | Scenarios | Bundle Size |",
        "|---|---|---:|---:|",
    ]
    for st in plan["stages"]:
        tier = plan["stage_models_snapshot"].get(st, "n/a")
        sc_count = len(plan["scenarios_by_stage"].get(st, []))
        bsize = plan["bundle_sizes"].get(st, 0)
        lines.append(f"| `{st}` | `{tier}` | {sc_count} | {bsize:,} chars (~{bsize // 4:,} tok) |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect, plan, and validate repeatable nf1-swarm model-tier evaluations."
    )
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[2]),
        help="Repository root directory (defaults to this repo).",
    )
    parser.add_argument(
        "--ref",
        default="HEAD",
        help="Git ref to load harness bundles from (default: HEAD).",
    )
    parser.add_argument(
        "--models",
        default=",".join(DEFAULT_MODELS),
        help="Comma-separated model tiers to evaluate (default: inherit,flash,flash_lite).",
    )
    parser.add_argument(
        "--stages",
        default=",".join(MODEL_TIER_STAGES),
        help=(
            "Comma-separated stages to include, or 'all' "
            f"(default: {','.join(MODEL_TIER_STAGES)})."
        ),
    )
    parser.add_argument(
        "--trials",
        type=int,
        default=3,
        help="Number of repeated trials per (model, scenario) pair (default: 3).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional output JSON filename under experiments/model-tier-stability/data/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build and print the benchmark plan without running any LLM agents.",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output format for --dry-run (default: json).",
    )
    parser.add_argument(
        "--list-stages",
        action="store_true",
        help="List all configured pipeline stages, current tiers, and scenario counts.",
    )
    parser.add_argument(
        "--list-scenarios",
        action="store_true",
        help="List all deterministic evaluation scenarios.",
    )
    parser.add_argument(
        "--validate-report",
        metavar="PATH",
        help="Validate an existing model-tier stability JSON report.",
    )
    parsed = parser.parse_args(argv)
    repo = Path(parsed.repo_root).resolve()

    if parsed.validate_report:
        report_path = Path(parsed.validate_report)
        if not report_path.is_file():
            print(f"ERROR: report not found: {report_path}", file=sys.stderr)
            return 2
        report = json.loads(report_path.read_text(encoding="utf-8"))
        errors = validate_model_tier_report(report)
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        res = report["result"]
        print(
            f"OK: {report_path} ({len(res['models'])} models, "
            f"{res['trials']} trials, {res['total_calls']} calls)"
        )
        return 0

    if parsed.list_stages:
        stage_models = _MC_MOD.load_stage_models(repo / "scripts" / "workflows" / "stage_models.yaml")
        counts: dict[str, int] = {st: 0 for st in AB_EVAL_STAGES}
        for sc in SCENARIOS:
            counts[sc["role"]] = counts.get(sc["role"], 0) + 1
        payload = {
            "model_tier_stages": list(MODEL_TIER_STAGES),
            "ab_eval_stages": list(AB_EVAL_STAGES),
            "stage_models": stage_models,
            "scenario_counts": counts,
        }
        print(json.dumps(payload, indent=2))
        return 0

    if parsed.list_scenarios:
        payload = [
            {
                "id": sc["id"],
                "role": sc["role"],
                "kind": sc.get("kind", "behavioral"),
                "title": sc["title"],
            }
            for sc in SCENARIOS
        ]
        print(json.dumps(payload, indent=2))
        return 0

    if parsed.dry_run:
        plan = build_model_tier_plan(
            repo,
            ref=parsed.ref,
            models=parsed.models,
            stages=parsed.stages,
            trials=parsed.trials,
            output_name=parsed.output,
            config_path=repo / "scripts" / "workflows" / "stage_models.yaml",
        )
        if parsed.format == "markdown":
            print(_render_plan_markdown(plan), end="")
        else:
            print(json.dumps(plan, indent=2))
        return 0

    parser.print_help()
    print(
        "\nNOTE: Live agent execution runs via Antigravity `run_workflow` on "
        "`scripts/workflows/eval_harness.py` with `Args={'mode': 'model_tier', ...}`. "
        "Use `--dry-run`, `--list-stages`, `--list-scenarios`, or `--validate-report` from the CLI.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
