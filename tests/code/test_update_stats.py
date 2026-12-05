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
