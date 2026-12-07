"""backfill_evidence_type: only the words that map to exactly one ECO term are converted. Offline."""
import pytest
from backfill_support import load_script

be = load_script("backfill_evidence_type")


def run(claim, stem="pending_x"):
    from pathlib import Path
    return be.transform(dict(claim), {"path": Path(f"claims/pending/{stem}.json")})


@pytest.mark.parametrize("old, eco", [("biochemical_proof", "ECO:0000181"), ("preclinical_in_vivo", "ECO:0000179"),
                                      ("cohort_study", "ECO:0000180"), ("rct", "ECO:0000180"), ("case_report", "ECO:0000180"),
                                      ("expert_opinion", "ECO:0000034")])
def test_one_to_one_words_are_converted(old, eco):
    c, notes = run({"evidence_type": old, "claim_text": "x", "notes": ""})
    assert c["evidence_type"] == eco and notes == []


def test_expert_opinion_on_a_secondary_claim_is_eco_0000033():
    assert run({"evidence_type": "expert_opinion", "source_tier": "secondary"})[0]["evidence_type"] == "ECO:0000033"


@pytest.mark.parametrize("text", ["Hydropathy analysis shows a hydrophilic protein.", "A GTP-binding motif is present."])
def test_a_computational_claim_that_does_not_mention_similarity_is_eco_0007672(text):
    assert run({"evidence_type": "computational", "claim_text": text, "notes": "Full text"})[0]["evidence_type"] == "ECO:0007672"


@pytest.mark.parametrize("field", ["claim_text", "notes"])
@pytest.mark.parametrize("word", ["sequence similarity", "homologous", "23% conservation", "FASTA search"])
def test_a_computational_claim_mentioning_similarity_is_left_and_reported(field, word):
    claim = {"evidence_type": "computational", "claim_text": "x", "notes": "y", field: f"about {word}"}
    c, notes = run(claim)
    assert c["evidence_type"] == "computational" and len(notes) == 1 and "ECO:0000044" in notes[0]["message"]


@pytest.mark.parametrize("old", ["preclinical_in_vitro", "systematic_review"])
def test_in_vitro_and_systematic_review_are_left_and_reported(old):
    c, notes = run({"evidence_type": old})
    assert c["evidence_type"] == old and len(notes) == 1


def test_pending_4ba891d6_is_left_whatever_its_word():
    c, notes = run({"evidence_type": "case_report"}, stem="pending_4ba891d6")
    assert c["evidence_type"] == "case_report" and "review-sourced" in notes[0]["message"]


def test_an_already_converted_claim_is_unchanged_and_an_unknown_word_is_reported():
    assert run({"evidence_type": "ECO:0000180"}) == ({"evidence_type": "ECO:0000180"}, [])
    c, notes = run({"evidence_type": "voodoo"})
    assert c["evidence_type"] == "voodoo" and "unknown" in notes[0]["message"]
