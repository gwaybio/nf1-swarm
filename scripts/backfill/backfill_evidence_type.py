#!/usr/bin/env python3
"""Convert evidence_type to ECO terms where the old word maps to exactly one term (issue 186, decision (c)).

  biochemical_proof -> ECO:0000181    preclinical_in_vivo -> ECO:0000179
  cohort_study, rct, case_report -> ECO:0000180
  expert_opinion -> ECO:0000034, or ECO:0000033 when source_tier is secondary
  computational -> ECO:0007672, except a claim whose claim_text or notes mention similarity or homology
                   (a keyword screen only: whether it is ECO:0000044 is Dirk's call, so it is left and reported)
Left as they are, and reported for Dirk: every preclinical_in_vitro claim (ECO:0000178 or ECO:0000181 depends
on the assay), the two systematic_review claims (review-sourced: they become secondary claims with ECO:0000033
and cited_pmids, which needs the primary papers named), and pending_4ba891d6 (source title "Neurofibromatosis
type 1": review-sourced?). Those fail validation until Dirk edits them.

Usage: uv run python scripts/backfill/backfill_evidence_type.py [--apply]
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import label, run_backfill  # noqa: E402

DIRECT = {"biochemical_proof": "ECO:0000181", "preclinical_in_vivo": "ECO:0000179", "cohort_study": "ECO:0000180",
          "rct": "ECO:0000180", "case_report": "ECO:0000180"}
SIMILARITY = re.compile(r"similar|homolog|identity|conserv|sequence comparison|FASTA|BLAST|alignment", re.I)
HOLD = {"pending_4ba891d6": "source title 'Neurofibromatosis type 1' (Nat Rev Dis Primers 2017) and its notes say the statement cites "
                            "primary papers: is it review-sourced? If so it is a secondary claim with ECO:0000033 and cited_pmids"}


def transform(claim, ctx):
    old, notes = claim.get("evidence_type"), []
    stem = label(ctx["path"])
    if stem in HOLD:
        notes.append({"field": "evidence_type", "message": f"left as {old!r}: {HOLD[stem]}"})
    elif old in DIRECT:
        claim["evidence_type"] = DIRECT[old]
    elif old == "expert_opinion":
        claim["evidence_type"] = "ECO:0000033" if claim.get("source_tier") == "secondary" else "ECO:0000034"
    elif old == "computational":
        if SIMILARITY.search(claim.get("claim_text", "") + " " + claim.get("notes", "")):
            notes.append({"field": "evidence_type", "message": "left as 'computational': the text or notes mention sequence "
                          "similarity or homology; ECO:0000044 (sequence similarity) or ECO:0007672 (computational)?"})
        else:
            claim["evidence_type"] = "ECO:0007672"
    elif old == "preclinical_in_vitro":
        notes.append({"field": "evidence_type", "message": "left as 'preclinical_in_vitro': ECO:0000178 (in vivo assay, cells in "
                      "culture) or ECO:0000181 (in vitro assay, cell-free) depends on the assay in the methods"})
    elif old == "systematic_review":
        notes.append({"field": "evidence_type", "message": "left as 'systematic_review': a review-sourced claim becomes a secondary "
                      "claim (source_tier secondary, ECO:0000033, cited_pmids naming the primary paper)"})
    elif isinstance(old, str) and old.startswith("ECO:"):
        pass
    else:
        notes.append({"field": "evidence_type", "message": f"unknown evidence_type {old!r}; left alone"})
    return claim, notes


if __name__ == "__main__":
    from collections import Counter
    run_backfill("backfill_evidence_type", transform, touches=["evidence_type"], fields=["evidence_type"],
                 counts={f"evidence_type is {t}": (lambda c, t=t: c.get("evidence_type") == t)
                         for t in ["ECO:0000180", "ECO:0000179", "ECO:0000178", "ECO:0000181", "ECO:0007672", "ECO:0000044",
                                   "ECO:0000034", "ECO:0000033", "preclinical_in_vitro", "computational", "systematic_review",
                                   "case_report", "cohort_study", "expert_opinion", "preclinical_in_vivo", "biochemical_proof"]})
