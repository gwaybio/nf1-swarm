#!/usr/bin/env python3
"""Convert the organism enum to free text plus organism_id, and list what a person must decide (issue 186, decision (h)).

organism human, mouse, rat, zebrafish: kept as the text and given its NCBI Taxonomy id (9606, 10090, 10116, 7955).
organism yeast, drosophila, other: kept as the text, no organism_id (the species is not recorded, so none is chosen).
organism in_vitro: removed (it describes the system, not an organism) and reported: Dirk names the organism.
A claim with no organism whose claim_text names an organism, a cell system or a construct is reported for Dirk
(a keyword screen of the claim text only; it sets nothing).

Usage: uv run python scripts/backfill/backfill_organism.py [--apply]
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import run_backfill  # noqa: E402

TAXON = {"human": "NCBITaxon:9606", "mouse": "NCBITaxon:10090", "rat": "NCBITaxon:10116", "zebrafish": "NCBITaxon:7955"}
NAMED = re.compile(r"\b(mouse|mice|murine|rat|rats|zebrafish|drosophila|yeast|S\. cerevisiae|E\. coli|cell lines?|cultured|"
                   r"fibroblasts?|knockout|knock-out|transgenic|xenograft|mutant|construct|plasmid|fusion protein|fragment|"
                   r"transfect\w*|expressing|GST-\w+|HeLa|\w+-null|heterozygous|homozygous)\b", re.I)


def transform(claim, ctx):
    notes, org = [], claim.get("organism")
    if org in TAXON:
        claim["organism_id"] = TAXON[org]
    elif org in ("yeast", "drosophila", "other"):
        notes.append({"field": "organism", "message": f"organism {org!r} kept as text; the species is not recorded, so no organism_id "
                      "(Dirk: which species and NCBITaxon id?)"})
    elif org == "in_vitro":
        del claim["organism"]
        notes.append({"field": "organism", "message": "organism 'in_vitro' removed (it is not an organism); which organism are the cells, "
                      "extracts or proteins from, and the assay and construct?"})
    elif org is None:
        found = sorted({m.group(0).lower() for m in NAMED.finditer(claim.get("claim_text", ""))})
        if found:
            notes.append({"field": "organism", "message": f"no organism recorded and the claim text names {found}: context (organism, "
                          "cell line, construct, assay) for Dirk"})
    return claim, notes


if __name__ == "__main__":
    run_backfill("backfill_organism", transform, touches=["organism", "organism_id"], fields=["organism", "organism_id"],
                 counts={f"organism is {v}": (lambda c, v=v: c.get("organism") == v) for v in ["human", "yeast", "in_vitro"]})
