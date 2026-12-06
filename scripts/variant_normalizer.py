#!/usr/bin/env python3
"""Normalize an NF1 variant for Otto's grounding step (DESIGN.md A5).

Fills the `variant` object of a claim: the variant text and reference sequence exactly as the paper
wrote them stay untouched, and this adds the genomic HGVS on NC_000017.11 (GRCh38), the MANE Select
equivalents (NM_001042492.3 for c., NP_001035957.1 for p.), and the tool, its version and the date.

It uses VariantValidator (https://rest.variantvalidator.org). A bare c. position is ambiguous (the MANE
Select transcript has 63 more coding bases than NM_000267 after c.4110), so a variant with no reference
sequence is never normalized: the tool refuses instead of guessing one.

Usage:
  uv run python scripts/variant_normalizer.py --text c.4111G\\>A --reference NM_000267.3
  uv run python scripts/variant_normalizer.py --text NM_001042492.3:c.2970_2972del --reference "not stated"
  uv run python scripts/variant_normalizer.py --claim claims/pending/pending_1234abcd.json
Prints the variant object as JSON (the claim file is never written).
Exit: 0 normalized, 1 the variant cannot be normalized (reason printed), 2 could not run (network).
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

BASE = "https://rest.variantvalidator.org/VariantValidator/variantvalidator"
TOOL = "VariantValidator"
GENOME_BUILD = "GRCh38"
GENOMIC_ACCESSION = "NC_000017.11"
MANE_TRANSCRIPT = "NM_001042492.3"
MANE_PROTEIN = "NP_001035957.1"
GENE = "NF1"
NOT_STATED = "not stated"
REFSEQ_RE = re.compile(r"^(NM|NC|NG|NR|NP)_[0-9]+\.[0-9]+$")


class CannotNormalize(Exception):
    """The variant is not one this tool can map; the message says why and what Otto or Dirk must supply."""


class CannotRun(Exception):
    """VariantValidator could not be reached or answered something unusable."""


def fetch_json(url):
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            last = e
        time.sleep(1 + attempt * 2)
    raise CannotRun(f"{type(last).__name__}: {last}")


def description(text, reference_sequence):
    """The string to submit: the variant as written, with its reference sequence when it has none.

    The reference sequence is the paper's. It is never filled in: with neither an accession in the text
    nor a stated reference sequence the variant is refused.
    """
    text = (text or "").strip()
    reference = (reference_sequence or "").strip()
    if not text:
        raise CannotNormalize("the variant text is empty")
    if ":" in text:
        acc = text.split(":", 1)[0]
        if not REFSEQ_RE.match(acc):
            raise CannotNormalize(f"{acc!r} is not a RefSeq accession with a version")
        return text
    if reference.lower() == NOT_STATED or not reference:
        raise CannotNormalize(
            f"{text!r} has no reference sequence (not stated in the paper); a bare c. position is ambiguous "
            f"between NM_000267 and {MANE_TRANSCRIPT}, so it is not normalized. Ask Dirk to read the paper's "
            "methods for the transcript.")
    if not REFSEQ_RE.match(reference):
        raise CannotNormalize(f"reference sequence {reference!r} is not a RefSeq accession with a version")
    return f"{reference}:{text}"


def query(desc, fetch):
    url = f"{BASE}/{GENOME_BUILD}/{urllib.parse.quote(desc, safe='')}/mane_select?content-type=application/json"
    data = fetch(url)
    if not isinstance(data, dict) or "flag" not in data:
        raise CannotRun(f"unexpected VariantValidator answer: {str(data)[:200]}")
    return data


def result_entry(data, desc):
    """(entry, metadata): the one variant block of an answer, or CannotNormalize with VariantValidator's warnings."""
    blocks = [v for k, v in data.items() if k not in ("flag", "metadata") and isinstance(v, dict)]
    good = [b for b in blocks if b.get("hgvs_transcript_variant")]
    if data.get("flag") != "gene_variant" or len(good) != 1:
        warnings = [w for b in blocks for w in b.get("validation_warnings") or [] if not w.startswith("Lovd")]
        raise CannotNormalize(f"VariantValidator cannot map {desc}: " + ("; ".join(warnings) or f"flag {data.get('flag')!r}"))
    return good[0], data.get("metadata") or {}


def genomic_of(entry, desc):
    loci = (entry.get("primary_assembly_loci") or {}).get(GENOME_BUILD.lower()) or {}
    g = loci.get("hgvs_genomic_description")
    if not isinstance(g, str) or not g.startswith(f"{GENOMIC_ACCESSION}:g."):
        raise CannotNormalize(f"{desc} has no genomic description on {GENOMIC_ACCESSION}")
    return g


def normalize(text, reference_sequence, fetch=fetch_json, today=None):
    """The normalized part of a claim's `variant` object for one variant, as written plus its reference sequence."""
    desc = description(text, reference_sequence)
    if re.search(r":p\.", desc):
        raise CannotNormalize(f"{desc} is protein-level: it maps to more than one genomic change; "
                              "ask Dirk for the c. or g. form the paper gives")
    first = query(desc, fetch)
    entry, meta = result_entry(first, desc)
    if entry.get("gene_symbol") != GENE:
        raise CannotNormalize(f"{desc} is in {entry.get('gene_symbol')!r}, not {GENE}")
    genomic = genomic_of(entry, desc)
    if str(entry["hgvs_transcript_variant"]).startswith(MANE_TRANSCRIPT + ":"):
        mane = entry                       # the variant was written on the MANE transcript already
    else:                                  # an older transcript: project through the genome to MANE Select
        mane, _ = result_entry(query(genomic, fetch), genomic)
        if not str(mane["hgvs_transcript_variant"]).startswith(MANE_TRANSCRIPT + ":"):
            raise CannotNormalize(f"{genomic} has no {MANE_TRANSCRIPT} equivalent "
                                  f"(got {mane['hgvs_transcript_variant']})")
    protein = (mane.get("hgvs_predicted_protein_consequence") or {}).get("tlr")
    if not isinstance(protein, str) or not protein.startswith(MANE_PROTEIN + ":p."):
        raise CannotNormalize(f"{genomic} has no {MANE_PROTEIN} protein consequence (got {protein!r})")
    version = meta.get("variantvalidator_version")
    if not version:
        raise CannotRun("VariantValidator did not report its version")
    return {"genomic_hgvs": genomic, "mane_c_hgvs": mane["hgvs_transcript_variant"], "mane_p_hgvs": protein,
            "tool": TOOL, "tool_version": version, "normalized_date": (today or date.today()).isoformat()}


def normalize_variant_object(variant, fetch=fetch_json, today=None):
    """A claim's `variant` object with the normalized fields added; text and reference_sequence are kept as they are."""
    if not isinstance(variant, dict) or not variant.get("text") or not variant.get("reference_sequence"):
        raise CannotNormalize("the variant object needs text and reference_sequence as the paper wrote them")
    out = {"text": variant["text"], "reference_sequence": variant["reference_sequence"]}
    out.update(normalize(variant["text"], variant["reference_sequence"], fetch, today))
    return out


def main(argv=None, fetch=fetch_json):
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--text", help="the variant exactly as the paper wrote it")
    ap.add_argument("--reference", default=NOT_STATED, help="the reference sequence as the paper wrote it (default: not stated)")
    ap.add_argument("--claim", help="a claim file whose `variant` object is normalized")
    args = ap.parse_args(argv)
    try:
        if args.claim:
            variant = json.load(open(args.claim)).get("variant")
        elif args.text:
            variant = {"text": args.text, "reference_sequence": args.reference}
        else:
            ap.error("give --text or --claim")
        print(json.dumps(normalize_variant_object(variant, fetch), indent=2))
        return 0
    except CannotNormalize as e:
        print(f"CANNOT NORMALIZE: {e}", file=sys.stderr)
        return 1
    except CannotRun as e:
        print(f"ERROR: could not run: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
