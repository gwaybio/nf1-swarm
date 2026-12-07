#!/usr/bin/env python3
"""Prefix the source identifiers: source_pmid -> PMID:..., source_doi -> DOI:..., cited_pmids -> PMID:... (issue 186).

Only a bare PMID or DOI is changed; a value that already has its prefix is left alone, and a value that is
neither is reported (never repaired). supporting_dois is not touched: its entries already use either prefix.

Usage: uv run python scripts/backfill/backfill_identifiers.py [--apply]
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import run_backfill  # noqa: E402

FIELDS = ["source_pmid", "source_doi", "cited_pmids"]


def transform(claim, ctx):
    notes = []

    def one(value, prefix, bare, field):
        if not isinstance(value, str):
            return value
        if re.fullmatch(prefix + bare, value):
            return value
        if re.fullmatch(bare, value):
            return f"{prefix}{value}"
        notes.append({"field": field, "message": f"{field} value {value!r} is neither bare nor prefixed; left alone"})
        return value

    if claim.get("source_pmid") is not None:
        claim["source_pmid"] = one(claim["source_pmid"], "PMID:", r"[0-9]+", "source_pmid")
    if claim.get("source_doi") is not None:
        claim["source_doi"] = one(claim["source_doi"], "DOI:", r"10\.\S+", "source_doi")
    if isinstance(claim.get("cited_pmids"), list):
        claim["cited_pmids"] = [one(v, "PMID:", r"[0-9]{6,8}", "cited_pmids") for v in claim["cited_pmids"]]
    return claim, notes


if __name__ == "__main__":
    run_backfill("backfill_identifiers", transform, touches=FIELDS, fields=FIELDS, counts={
        "source_pmid is PMID:...": lambda c: str(c.get("source_pmid") or "").startswith("PMID:"),
        "source_doi is DOI:...": lambda c: str(c.get("source_doi") or "").startswith("DOI:"),
        "cited_pmids all PMID:...": lambda c: bool(c.get("cited_pmids")) and all(str(x).startswith("PMID:") for x in c["cited_pmids"])})
