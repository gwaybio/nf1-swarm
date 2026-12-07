"""backfill_source_date: the PubMed date rule, never overwriting, never inventing. Offline (PubMed is faked)."""
import json

import pytest
from backfill_support import load_script, read, tree

sd = load_script("backfill_source_date")

ENTRIES = {"2116237": {"pubdate": "1990 Aug 10", "epubdate": ""},               # full print date
           "25074460": {"pubdate": "2015 May", "epubdate": "2014 Jul 30"},       # month only: use the epub date
           "32187457": {"pubdate": "2020 Apr 9", "epubdate": "2020 Mar 18"},     # both full: the print date
           "11111111": {"pubdate": "2019", "epubdate": "2019 Jan"}}              # no day anywhere


@pytest.mark.parametrize("text, iso", [("2020 Apr 9", "2020-04-09"), ("1990 Nov 16", "1990-11-16"), ("2015 May", None),
                                       ("2015", None), ("", None), (None, None), ("2020 Foo 9", None), ("2020 Apr 31x", None)])
def test_full_date_needs_a_year_month_and_day(text, iso):
    assert sd.full_date(text) == iso


def test_the_rule_reproduces_the_dates_already_in_the_corpus():
    got = {p: sd.paper_date(e) for p, e in ENTRIES.items()}
    assert got["2116237"] == "1990-08-10" and got["25074460"] == "2014-07-30" and got["32187457"] == "2020-04-09"
    assert got["11111111"] is None


def run(claim):
    return sd.transform(dict(claim), {"pubmed": {"entries": ENTRIES}})


def test_a_missing_date_is_filled_from_pubmed_for_a_prefixed_or_bare_pmid():
    assert run({"source_pmid": "PMID:2116237", "source_year": 1990})[0]["source_date"] == "1990-08-10"
    assert run({"source_pmid": "2116237", "source_year": 1990})[0]["source_date"] == "1990-08-10"


def test_an_existing_date_is_never_overwritten_but_a_difference_is_reported():
    c, notes = run({"source_pmid": "PMID:2116237", "source_year": 1990, "source_date": "1990-08-11"})
    assert c["source_date"] == "1990-08-11" and any("differs from PubMed" in n["message"] for n in notes)


def test_a_paper_with_no_full_date_or_an_unknown_pmid_is_left_empty_and_reported():
    for pmid in ("PMID:11111111", "PMID:99999999"):
        c, notes = run({"source_pmid": pmid, "source_year": 2019})
        assert "source_date" not in c and len(notes) == 1 and "left empty" in notes[0]["message"]


def test_source_year_becomes_the_year_of_source_date_even_when_the_online_year_is_earlier():
    c, notes = run({"source_pmid": "PMID:25074460", "source_year": 2015})
    assert c["source_year"] == 2014 and c["source_date"] == "2014-07-30" and notes == []
    c, _ = run({"source_pmid": "PMID:2116237", "source_year": 1990})
    assert c["source_year"] == 1990


def test_source_year_is_not_touched_when_no_date_is_known():
    c, _ = run({"source_pmid": "PMID:11111111", "source_year": 2019})
    assert c["source_year"] == 2019


def test_the_run_asks_pubmed_once_for_the_distinct_pmids_and_saves_the_answer(tmp_path):
    root = tree(tmp_path, **{"pending/a": {"source_pmid": "PMID:2116237", "source_year": 1990},
                             "pending/b": {"source_pmid": "PMID:2116237", "source_year": 1990}})
    asked = []

    def fake(pmids):
        asked.append(sorted(pmids))
        return {"retrieved": "x", "entries": {"2116237": ENTRIES["2116237"]}}
    data = tmp_path / "data" / "p.json"
    sd.main(["--apply"], claims_dir=root, reports_dir=tmp_path / "r", fetcher=fake, data_path=data)
    assert asked == [["2116237"]] and json.loads(data.read_text())["entries"]["2116237"]["pubdate"] == "1990 Aug 10"
    assert read(root, "pending/a")["source_date"] == "1990-08-10" and read(root, "pending/b")["source_date"] == "1990-08-10"


def test_a_saved_answer_makes_no_request(tmp_path):
    root = tree(tmp_path, **{"pending/a": {"source_pmid": "PMID:2116237", "source_year": 1990}})
    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps({"entries": {"2116237": ENTRIES["2116237"]}}))

    def never(pmids):
        raise AssertionError("asked PubMed")
    sd.main(["--apply", "--pubmed-json", str(saved)], claims_dir=root, reports_dir=tmp_path / "r", fetcher=never,
            data_path=tmp_path / "unused.json")
    assert read(root, "pending/a")["source_date"] == "1990-08-10" and not (tmp_path / "unused.json").exists()
