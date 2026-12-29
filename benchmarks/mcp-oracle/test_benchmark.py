import json

import pytest
import run_benchmark as bench


def test_pending_not_scored(tmp_path):
    assert bench.load_cases(tmp_path, "approved") == []
    (tmp_path / "approved").mkdir()
    (tmp_path / "approved/001.json").write_text("{}")
    with pytest.raises(ValueError):
        bench.load_cases(tmp_path, "approved")


def test_rank_and_integrity():
    case = bench.Case(
        id="NF1-001",
        category="trial",
        question="Responders?",
        tool="search_claims",
        query="response",
        claim_id="C1",
        pmid="PMID:1",
        quote="exact",
        as_of_year=2020,
    )
    row = {
        "claim_id": "C1",
        "source_pmid": "PMID:1",
        "source_quote": "exact",
        "source_date": "2020",
    }
    rows = [dict(row, claim_id="C2"), row]
    result = bench.score(case, {"claims": rows})
    assert result["rank"] == 2 and not result["errors"]
    rows[0]["source_date"] = "2021"
    row.update(source_pmid="PMID:2", source_quote="changed")
    assert set(bench.score(case, {"claims": rows})["errors"]) == {
        "date",
        "citation",
        "quote",
    }
    assert "missing" in bench.score(case, {"claims": []})["errors"]


def test_entity_top_one():
    case = bench.Case(
        id="NF1-002",
        category="alias",
        question="Alias?",
        tool="resolve_entity",
        query="OPG",
        curie="MONDO:1",
    )
    assert bench.score(case, {"matches": [{"curie": "MONDO:1"}]})["errors"] == []
    assert bench.score(case, {"matches": []})["errors"]


def test_no_approved_is_not_a_pass():
    assert bench.summary([]) == {"status": "NOT SCORED", "count": 0}
    rows = [
        {"tool": "search_claims", "rank": 2, "errors": [], "ms": 1},
        {"tool": "search_claims", "rank": None, "errors": ["missing"], "ms": 3},
    ]
    stats = bench.summary(rows)
    assert stats["recall@10"] == 0.5 and stats["mrr@10"] == 0.25
    assert stats["status"] == "FAIL"


def test_review_required(tmp_path):
    folder = tmp_path / "approved"
    folder.mkdir()
    case: dict = {
        "id": "NF1-001",
        "category": "alias",
        "question": "Alias?",
        "tool": "resolve_entity",
        "query": "OPG",
        "curie": "MONDO:1",
    }
    path = folder / "NF1-001.json"
    path.write_text(json.dumps(case))
    with pytest.raises(ValueError):
        bench.load_cases(tmp_path, "approved")
    case["review"] = {
        "reviewer": "test",
        "reviewed_at": "2025-01-01",
        "source": "fixture",
    }
    path.write_text(json.dumps(case))
    assert len(bench.load_cases(tmp_path, "approved")) == 1


def test_cli_empty(tmp_path):
    assert bench.main([], tmp_path, tmp_path) == 0
    assert "NOT SCORED" in (tmp_path / "summary.md").read_text()


def test_chain_and_assay():
    step = {
        "name": "activity",
        "query": "GAP",
        "tool": "search_claims",
        "claim_id": "C1",
        "pmid": "PMID:1",
        "quote": "measured",
        "year": 1990,
        "assay": "binding",
        "evidence_type": "ECO:0000181",
        "evidence_strength": 3,
        "interpretation": "activity only",
    }
    case = bench.Chain(
        id="NF1-021",
        tier=3,
        question="Chain?",
        category="test",
        steps=[step, dict(step, name="translation", year=2020)],
    )
    hit = {
        "claim_id": "C1",
        "source_pmid": "PMID:1",
        "source_quote": "measured",
        "source_year": 1990,
        "assay": "other",
        "evidence_strength": 4,
        "evidence_type": "ECO:0000181",
    }
    assert set(bench.score(case.steps[0], {"claims": [hit]})["errors"]) == {
        "assay",
        "evidence_strength",
    }
    with pytest.raises(ValueError):
        bench.Chain.model_validate(
            {**case.model_dump(), "steps": list(reversed(case.steps))}
        )


def test_publication_gap_is_not_a_ranking_failure():
    step = bench.Step(
        name="missing",
        tool="search_claims",
        query="trial",
        pmid="PMID:12",
        year=2013,
        interpretation="verify endpoint",
    )
    assert bench.score(step, {"claims": []}, set())["errors"] == ["knowledge gap"]
    assert bench.score(step, {"claims": []}, {"PMID:12"})["errors"] == [
        "needs claim review"
    ]


def test_label_matters():
    step = bench.Step(
        name="disease",
        tool="resolve_entity",
        query="pNF",
        label="Disease",
        curie="MONDO:1",
        interpretation="diagnosis",
    )
    assert bench.score(step, {"matches": [{"curie": "MONDO:1", "label": "Phenotype"}]})[
        "errors"
    ]


def test_chain_rollup_does_not_count_gaps_as_retrieval_misses():
    base = {"id": "NF1-021", "tier": 3, "tool": "search_claims", "ms": 2}
    stats = bench.summary(
        [dict(base, errors=[], rank=2), dict(base, errors=["knowledge gap"], rank=None)]
    )
    assert stats["questions"] == 1 and stats["questions_failed"] == 1
    assert stats["recall@10"] == 1 and stats["chains"]["NF1-021"] == "1/2"


def test_strength_filter_checks_every_result():
    hits = [{"claim_id": "C1", "evidence_strength": 4}]
    assert bench.filtered_rank(hits, "C1", 4) == 1
    assert bench.filtered_rank(hits, "C2", 4) is None
    with pytest.raises(ValueError):
        bench.filtered_rank(
            hits + [{"claim_id": "C2", "evidence_strength": 3}], "C1", 4
        )


def test_unresolved_milestones_cannot_be_approved():
    step = {
        "name": "mouse",
        "tool": "search_claims",
        "query": "trial",
        "pmid": "PMID:12",
        "year": 2013,
        "interpretation": "verify endpoint",
    }
    with pytest.raises(ValueError, match="Resolve publication gaps"):
        bench.Chain.model_validate(
            {
                "id": "NF1-022",
                "tier": 3,
                "category": "test",
                "question": "q",
                "review": {
                    "reviewer": "fixture",
                    "reviewed_at": "2025-01-01",
                    "source": "test",
                },
                "steps": [step, dict(step, name="human")],
            }
        )


def test_answer_must_be_present_in_retrieved_evidence():
    case = bench.Case(
        id="NF1-015",
        category="trial",
        question="Trial name?",
        query="mirdametinib",
        tool="search_claims",
        claim_id="C1",
        pmid="PMID:1",
        quote="results",
        answer_token="NF106",
    )
    row = {
        "claim_id": "C1",
        "source_pmid": "PMID:1",
        "source_quote": "results",
        "claim_text": "Results only",
    }
    assert bench.score(case, {"claims": [row]})["errors"] == ["answer missing"]
    row["claim_text"] = "The NF106 trial"
    assert not bench.score(case, {"claims": [row]})["errors"]
    with pytest.raises(ValueError):
        bench.Case.model_validate({**case.model_dump(), "query": "NF106 population"})


def test_search_claims_rrf_validation_args_and_scoring():
    case = bench.Case(
        id="NF1-027",
        tier=2,
        category="hybrid RRF retrieval",
        question="RRF?",
        tool="search_claims_rrf",
        query="selumetinib pain KOMET placebo",
        entities=["CHEBI:90227"],
        claim_id="C25180",
        pmid="PMID:40473450",
        answer_token="PAINS-pNF",
    )
    assert bench.build_tool_args(case) == {
        "query": "selumetinib pain KOMET placebo",
        "limit": 10,
        "entities": ["CHEBI:90227"],
    }
    row = {
        "claim_id": "C25180",
        "paper": "PMID:40473450",
        "why": "rrf",
        "claim_text": "PAINS-pNF chronic pain score",
    }
    result = bench.score(case, {"claims": [{"claim_id": "C1"}, row]})
    assert result["rank"] == 2 and result["errors"] == []
    bad = dict(row, paper="PMID:999", claim_text="No endpoint token")
    assert set(bench.score(case, {"claims": [bad]})["errors"]) == {
        "citation",
        "answer missing",
    }
    assert bench.score(case, {"claims": []})["errors"] == ["missing"]
    with pytest.raises(ValueError):
        bench.Case.model_validate({**case.model_dump(), "entities": []})
    with pytest.raises(ValueError):
        bench.Case.model_validate({**case.model_dump(), "query": "PAINS-pNF pain"})


def test_list_assertions_validation_args_and_scoring():
    case = bench.Case(
        id="NF1-023",
        tier=1,
        category="assertion listing",
        question="Established assertions?",
        tool="list_assertions",
        verdict="established",
        status="accepted",
        assertion_id="A0004",
    )
    assert bench.build_tool_args(case) == {
        "status": "accepted",
        "limit": 100,
        "verdict": "established",
    }
    payload = {
        "assertions": [
            {"assertion_id": "A0004", "verdict": "established", "status": "accepted"}
        ]
    }
    res = bench.score(case, payload)
    assert res["rank"] == 1 and res["errors"] == []
    bad_payload = {
        "assertions": [
            {"assertion_id": "A0004", "verdict": "supported", "status": "superseded"}
        ]
    }
    assert set(bench.score(case, bad_payload)["errors"]) == {"verdict", "status"}
    assert bench.score(case, {"assertions": []})["errors"] == ["missing"]
    with pytest.raises(ValueError):
        bench.Case.model_validate({**case.model_dump(), "query": "not allowed"})


def test_get_assertion_validation_args_and_scoring():
    case = bench.Case(
        id="NF1-024",
        tier=2,
        category="assertion retrieval",
        question="A0001 details?",
        tool="get_assertion",
        assertion_id="A0001",
        verdict="supported",
        status="accepted",
        claim_id="C0013",
        role="supports",
        pmid="PMID:32187457",
        answer_token="KOMET",
    )
    assert bench.build_tool_args(case) == {"assertion_id": "A0001"}
    payload = {
        "found": True,
        "assertion_id": "A0001",
        "assertion": {
            "assertion_id": "A0001",
            "verdict": "supported",
            "status": "accepted",
            "statement": "Supported because KOMET did not reach significance.",
        },
        "evidence": [
            {"claim_id": "C0013", "role": "supports", "pmid": "PMID:32187457"}
        ],
    }
    res = bench.score(case, payload)
    assert res["rank"] == 1 and res["errors"] == []
    assert bench.score(case, {"found": False, "assertion": None})["errors"] == [
        "missing"
    ]
    bad_ev = {
        **payload,
        "evidence": [
            {"claim_id": "C0013", "role": "challenges", "pmid": "PMID:99999999"}
        ],
    }
    assert set(bench.score(case, bad_ev)["errors"]) == {"role", "citation"}
    with pytest.raises(ValueError):
        bench.Case(
            id="NF1-024",
            category="assertion retrieval",
            question="Role without claim?",
            tool="get_assertion",
            assertion_id="A0001",
            role="supports",
        )


def test_get_assertions_for_entity_and_dependent_assertions():
    ent_case = bench.Case(
        id="NF1-025",
        tier=2,
        category="assertion entity traversal",
        question="Selumetinib assertions?",
        tool="get_assertions_for_entity",
        curie="CHEBI:90227",
        assertion_id="A0001",
        verdict="supported",
        status="accepted",
        claim_id="C0013",
        role="supports",
    )
    assert bench.build_tool_args(ent_case) == {"entity_id": "CHEBI:90227"}
    ent_payload = {
        "entity_id": "CHEBI:90227",
        "assertion_ids": ["A0001", "A0008"],
        "assertions": [
            {
                "assertion_id": "A0001",
                "verdict": "supported",
                "status": "accepted",
                "claim_id": "C0013",
                "role": "supports",
            }
        ],
    }
    assert bench.score(ent_case, ent_payload)["errors"] == []
    assert bench.score(ent_case, {"assertion_ids": [], "assertions": []})["errors"] == [
        "missing"
    ]

    dep_case = bench.Case(
        id="NF1-026",
        tier=2,
        category="assertion provenance",
        question="Dependent assertions?",
        tool="get_dependent_assertions",
        claim_id="C25180",
        assertion_id="A0001",
        verdict="supported",
        status="accepted",
        role="challenges",
    )
    assert bench.build_tool_args(dep_case) == {"claim_id": "C25180"}
    dep_payload = {
        "claim_id": "C25180",
        "assertions": [
            {
                "assertion_id": "A0001",
                "verdict": "supported",
                "status": "accepted",
                "role": "challenges",
            }
        ],
    }
    assert bench.score(dep_case, dep_payload)["errors"] == []
    wrong_role = {
        "claim_id": "C25180",
        "assertions": [
            {
                "assertion_id": "A0001",
                "verdict": "supported",
                "status": "accepted",
                "role": "supports",
            }
        ],
    }
    assert bench.score(dep_case, wrong_role)["errors"] == ["role"]


def test_summary_reports_rrf_and_assertion_metrics():
    rows = [
        {"id": "NF1-023", "tool": "list_assertions", "rank": 1, "errors": [], "ms": 2},
        {
            "id": "NF1-024",
            "tool": "get_assertion",
            "rank": 1,
            "errors": ["verdict"],
            "ms": 3,
        },
        {
            "id": "NF1-027",
            "tool": "search_claims_rrf",
            "rank": 2,
            "errors": [],
            "ms": 10,
        },
    ]
    stats = bench.summary(rows)
    assert stats["assertion_accuracy"] == 0.5
    assert stats["rrf_recall@10"] == 1.0
    assert stats["rrf_mrr@10"] == 0.5
    assert stats["status"] == "FAIL"


def test_live_questions_validate():
    pending = bench.load_cases(bench.HERE / "questions", "pending")
    approved = bench.load_cases(bench.HERE / "questions", "approved")
    all_cases = pending + approved
    tools = {
        step.tool
        for case in all_cases
        for step in getattr(case, "steps", [case])
    }
    assert {
        "search_claims",
        "resolve_entity",
        "search_claims_rrf",
        "list_assertions",
        "get_assertion",
        "get_assertions_for_entity",
        "get_dependent_assertions",
    }.issubset(tools)
    assert all(case.review is None for case in pending)
    assert all(case.review is not None for case in approved)
