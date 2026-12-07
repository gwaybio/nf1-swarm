#!/usr/bin/env python3
"""Fill source_date (the paper's publication date, YYYY-MM-DD) from PubMed for every claim that lacks it (issue 186).

The date is PubMed's `pubdate` when it has a day, else its `epubdate` when that has a day; a paper PubMed
gives no full date for is reported and its claims are left without one (a day is never invented). This rule
reproduces all 53 source_dates already in the corpus. An existing source_date is never overwritten: a
difference from PubMed is reported.

source_year is set to the year of source_date, so the two never disagree. The rule: when the print date has no
day, source_date is the online (epub) date, and its year can be earlier than the print year (PMID 25074460:
print 2015 May, online 2014-07-30, so source_year 2014).

The PubMed answer is saved to scripts/backfill/data/pubmed_esummary.json (with the retrieval time) so the
run can be repeated offline: pass --pubmed-json to use a saved answer instead of the network.

Usage: uv run python scripts/backfill/backfill_source_date.py [--apply] [--pubmed-json FILE]
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import run_backfill  # noqa: E402

DATA = Path(__file__).parent / "data" / "pubmed_esummary.json"
ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def full_date(text):
    """'2020 Apr 9' -> '2020-04-09'; '2015 May', '2015' and '' -> None (no day, so no full date)."""
    m = re.fullmatch(r"(\d{4}) ([A-Z][a-z]{2}) (\d{1,2})", (text or "").strip())
    if not m or m.group(2) not in MONTHS:
        return None
    return f"{m.group(1)}-{MONTHS[m.group(2)]:02d}-{int(m.group(3)):02d}"


def paper_date(entry):
    return full_date(entry.get("pubdate")) or full_date(entry.get("epubdate"))


def fetch(pmids):
    params = {"db": "pubmed", "id": ",".join(sorted(pmids)), "retmode": "json", "tool": "nf1-swarm"}
    with urllib.request.urlopen(ESUMMARY + "?" + urllib.parse.urlencode(params), timeout=60) as r:
        result = json.loads(r.read().decode("utf-8"))["result"]
    return {"retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": ESUMMARY,
            "entries": {p: {k: result[p].get(k) for k in ("uid", "pubdate", "epubdate", "sortpubdate")}
                        for p in pmids if isinstance(result.get(p), dict) and "error" not in result[p]}}


def transform(claim, ctx):
    notes = []
    pmid = str(claim.get("source_pmid") or "").removeprefix("PMID:")
    entry = ctx["pubmed"]["entries"].get(pmid)
    date = paper_date(entry) if entry else None
    have = claim.get("source_date")
    if have is None:
        if date:
            claim["source_date"] = date
        else:
            why = "PubMed does not know this PMID" if entry is None else (
                f"PubMed gives no full date (pubdate {entry.get('pubdate')!r}, epubdate {entry.get('epubdate')!r})")
            notes.append({"field": "source_date", "message": f"PMID {pmid}: {why}; source_date left empty"})
    elif date and have != date:
        notes.append({"field": "source_date", "message": f"existing source_date {have} differs from PubMed {date}; kept"})
    sd = claim.get("source_date")
    if sd and claim.get("source_year") != int(sd[:4]):
        claim["source_year"] = int(sd[:4])   # the year of the online date when the print date has no day
    return claim, notes


def main(argv=None, claims_dir=None, reports_dir=None, fetcher=fetch, data_path=DATA):
    from common import CLAIMS, REPORTS, load_claims

    def extra(ap):
        ap.add_argument("--pubmed-json", type=Path, help="a saved PubMed answer (default: ask PubMed)")
    # the PubMed answer is needed before the run starts: read the claims once to know which PMIDs to ask for
    cd = claims_dir or CLAIMS
    pmids = {str(c.get("source_pmid")).removeprefix("PMID:") for c in load_claims(cd).values() if c.get("source_pmid")}
    pre = [a for a in (argv if argv is not None else sys.argv[1:])]
    saved = None
    if "--pubmed-json" in pre:
        saved = Path(pre[pre.index("--pubmed-json") + 1])
    pubmed = json.loads(saved.read_text()) if saved else fetcher(pmids)
    if "--apply" in pre and not saved:
        data_path.parent.mkdir(parents=True, exist_ok=True)
        data_path.write_text(json.dumps(pubmed, indent=2) + "\n")
    return run_backfill("backfill_source_date", transform, touches=["source_date", "source_year"], fields=["source_date", "source_year"], argv=argv,
                        counts={"source_year == year(source_date)": lambda c: bool(c.get("source_date")) and c.get("source_year") == int(c["source_date"][:4])},
                        claims_dir=cd, reports_dir=reports_dir or REPORTS, ctx={"pubmed": pubmed}, extra_args=extra)


if __name__ == "__main__":
    main()
