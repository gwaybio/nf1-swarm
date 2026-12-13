"""The README's 'Papers processed' counts every paper that has a claim file, in any folder."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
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
    assert "Unique triples" in block
    assert "| 100 | 25 | 10 | 12 | 2026-12-13 UTC |" in block
