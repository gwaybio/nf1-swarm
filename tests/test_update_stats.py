"""The README's 'Papers processed' counts every paper that has a claim file, in any folder."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_stats as us  # noqa: E402


def test_papers_counted_across_all_claim_states():
    claims = [
        {"source_pmid": "1", "status": "accepted"},
        {"source_pmid": "1", "status": "accepted"},      # same paper, two claims
        {"source_pmid": "2", "status": "pending"},       # a paper with only pending claims counts
        {"source_pmid": "", "source_doi": "10.1/x", "status": "rejected"},   # DOI when no PMID
        {"status": "pending"},                           # no source: not a paper
    ]
    assert us.unique_papers(claims) == 3


def test_provenance_lists_only_accepted_claims():
    claims = [
        {"source_pmid": "1", "claim_id": "C0001", "status": "accepted"},
        {"source_pmid": "2", "claim_id": "pending_ab", "status": "pending"},
    ]
    assert us.build_provenance(claims) == [("1", "", "C0001")]


def test_load_all_claims_reads_the_rejected_folder(tmp_path, monkeypatch):
    for name, status in (("accepted", "accepted"), ("pending", "pending"), ("rejected", "rejected")):
        d = tmp_path / name
        d.mkdir()
        (d / "x.json").write_text(f'{{"source_pmid": "{name}", "status": "{status}"}}')
        monkeypatch.setattr(us, f"CLAIMS_{name.upper()}", d)
    assert {c["status"] for c in us.load_all_claims()} == {"accepted", "pending", "rejected"}


def test_unique_triples_counts_distinct_accepted_edges_with_polarity():
    t_pos = {"subject_id": "NCBIGene:4763", "predicate": "GENE_ASSOCIATED_WITH_CONDITION", "object_id": "MONDO:0018975"}
    t_pos_explicit = {**t_pos, "result_polarity": "positive"}
    t_neg = {**t_pos, "result_polarity": "negative"}
    t_other = {"subject_id": "MONDO:0018975", "predicate": "HAS_PHENOTYPE", "object_id": "HP:0000957"}
    claims = [
        {"status": "accepted", "semantic_triple": t_pos},
        {"status": "accepted", "semantic_triple": t_pos_explicit},   # duplicate of t_pos
        {"status": "accepted", "semantic_triple": t_neg},            # distinct polarity
        {"status": "accepted", "semantic_triple": t_other},          # distinct edge
        {"status": "accepted", "semantic_triple": None},             # claim-only
        {"status": "pending", "semantic_triple": {"subject_id": "A", "predicate": "P", "object_id": "B"}},
        {"status": "rejected", "semantic_triple": {"subject_id": "C", "predicate": "P", "object_id": "D"}},
    ]
    assert us.unique_triples(claims) == 3


def test_build_stats_block_includes_unique_triples():
    block = us.build_stats_block(accepted=100, triples=25, pending=10, papers=12, updated="2026-12-13 UTC")
    assert "Accepted claims" in block
    assert "Assertions" not in block
    assert "Unique triples" in block
    assert "| 100 | 25 | 10 | 12 (~0.1%) | 2026-12-13 UTC |" in block


def test_format_papers_processed_uses_estimated_nf1_pubmed_total():
    assert us.ESTIMATED_NF1_PUBMED_TOTAL == 16_000
    assert us.format_papers_processed(730) == "730 (~4.6%)"
    assert us.format_papers_processed(1600) == "1600 (~10.0%)"


def test_build_graph_stats_block_renders_standalone_table():
    gstats = {
        "total_nodes": 12446,
        "biological_entities": 3359,
        "total_edges": 41880,
        "typed_biological_edges": 526,
        "entity_links": 32832,
    }
    block = us.build_graph_stats_block(gstats)
    assert "<!-- GRAPH_STATS_START -->" in block
    assert "<!-- GRAPH_STATS_END -->" in block
    assert "Total nodes" in block
    assert "Biological entities" in block
    assert "Typed biological edges" in block
    assert "Entity links" in block
    assert "| 12446 | 3359 | 41880 | 526 | 32832 |" in block


def test_compute_graph_stats_matches_plan_and_seeds(tmp_path):
    import shutil
    repo_root = Path(__file__).resolve().parents[1]
    for sub in ("accepted", "rejected", "pending"):
        (tmp_path / "claims" / sub).mkdir(parents=True)
    accepted_files = sorted((repo_root / "claims" / "accepted").glob("*.json"))[:5]
    for f in accepted_files:
        shutil.copy(f, tmp_path / "claims" / "accepted" / f.name)
    shutil.copytree(repo_root / "knowledge-graph" / "seeds", tmp_path / "knowledge-graph" / "seeds")

    g = us.compute_graph_stats(tmp_path)
    assert g["claims"] == 5
    assert g["biological_entities"] >= 19  # at least the seeded entities
    assert g["total_nodes"] == g["biological_entities"] + g["claims"] + g["publications"]
    assert g["total_edges"] == g["typed_biological_edges"] + g["entity_links"] + g["claims"]
    assert "NCBIGene:4763" in g["entities"]
    assert g["names"]["NCBIGene:4763"] == "NF1"


def test_count_assertions_by_verdict_and_stats_block(tmp_path):
    accepted = tmp_path / "assertions" / "accepted"
    samples = [
        ("established", "A0001", "accepted", "established"),
        ("supported", "A0002", "accepted", "supported"),
        ("supported", "A0003", "accepted", "supported"),
        ("conflicting", "A0004", "accepted", "conflicting"),
        ("insufficient", "A0005", "accepted", "insufficient"),
        ("supported", "A0006", "superseded", "supported"),  # superseded excluded from active counts
    ]
    for sub, aid, status, verdict in samples:
        d = accepted / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{aid}.json").write_text(
            f'{{"assertion_id": "{aid}", "status": "{status}", "verdict": "{verdict}"}}',
            encoding="utf-8",
        )

    counts = us.count_assertions_by_verdict(accepted)
    assert counts == {
        "established": 1,
        "supported": 2,
        "conflicting": 1,
        "refuted": 0,
        "insufficient": 1,
        "total": 5,
    }
    assert us.count_accepted_assertions(accepted) == 5

    block = us.build_assertion_stats_block(
        counts,
        question_papers=42,
        question_counts={"total": 15, "ready": 6, "raw": 7, "merged": 1, "dropped": 1},
        pending_assertions=2,
        rejected_assertions=3,
    )
    assert "<!-- ASSERTION_STATS_START -->" in block
    assert "<!-- ASSERTION_STATS_END -->" in block
    assert "#### Questions Backlog" in block
    assert "Papers mined" in block
    assert "Total questions" in block
    assert "| 42 | 15 | 7 | 6 | 1 | 1 |" in block
    assert "What is a question?" in block
    assert "**🟡 Raw:**" in block
    assert "**🟢 Ready:**" in block
    assert "**🔀 Merged:**" in block
    assert "**🗑️ Dropped:**" in block
    assert "#### Assertions & Verdicts" in block
    assert "What is an assertion?" in block
    assert "Established" in block
    assert "Insufficient (Gaps)" in block
    assert "| 1 | 2 | 1 | 0 | 1 | 5 | 2 | 3 |" in block


def test_count_question_papers_dedups_and_normalizes(tmp_path):
    csv_path = tmp_path / "mined_papers.csv"
    csv_path.write_text(
        "pmid,source_issue,mined_date,question_count,question_ids,status\n"
        "42389865,9912,2026-12-28,3,Q_1;Q_2;Q_3,mined\n"
        "PMID:42389865,9912,2026-12-28,3,Q_1;Q_2;Q_3,mined\n"
        "43088480,9913,2026-12-28,0,,no_questions\n"
        ",9914,2026-12-28,0,,no_full_text\n",
        encoding="utf-8",
    )
    assert us.count_question_papers(csv_path) == 2
    assert us.count_question_papers(tmp_path / "missing.csv") == 0


def test_count_questions_and_format(tmp_path):
    backlog = tmp_path / "backlog.jsonl"
    backlog.write_text(
        '{"question_id": "Q_1", "status": "ready"}\n'
        '{"question_id": "Q_2", "status": "ready"}\n'
        '{"question_id": "Q_3", "status": "raw"}\n'
        '{"question_id": "Q_4", "status": "merged"}\n'
        '{"question_id": "Q_5", "status": "dropped"}\n'
        "\n"
        "{invalid json\n",
        encoding="utf-8",
    )
    counts = us.count_questions(backlog)
    assert counts == {"total": 5, "ready": 2, "raw": 1, "merged": 1, "dropped": 1}
    assert us.format_question_counts(counts) == "5 (2 ready · 1 raw · 1 merged · 1 dropped)"
    assert us.count_questions(tmp_path / "missing.jsonl") == {"total": 0, "ready": 0, "raw": 0}
    assert us.format_question_counts({"total": 0, "ready": 0, "raw": 0}) == "0"
    assert us.format_question_counts(None) == "0"
