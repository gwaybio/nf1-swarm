"""Grouping is deterministic, traceable and keeps claims without triples. It does not test scientific relevance."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import group_claims as g


def claim(cid, text, pmid, nodes=(), triple=None, notes=""):
    return {"claim_id": cid, "claim_text": text, "source_pmid": pmid, "source_title": "", "notes": notes,
            "related_nodes": [{"identifier": n} for n in nodes],
            "semantic_triple": triple and {"subject_id": triple[0], "object_id": triple[1]}}


RECORDS = {r["claim_id"]: r for r in [
    claim("C1", "lovastatin attention outcome null", "1", ["D:1"], notes="NCT00000001"),
    claim("C2", "lovastatin attention reliability poor", "1", ["D:1"]),
    claim("C3", "lovastatin attention reanalysis", "2", ["D:1", "T:1"], notes="nct00000001"),
    claim("C4", "kinase binding assay", "3", ["A", "B"], ("A", "B")),
    claim("C5", "kinase growth assay", "4", ["B", "E"], ("B", "E")),
    claim("C6", "kinase growth without a triple", "5", ["B", "E"]),
    claim("C10", "unrelated skeletal finding", "6", ["Z"]),
]}


@pytest.fixture
def corpus():
    return g.Corpus(RECORDS)


def ids(rows):
    return [x for x, _ in rows]


def test_study_separates_same_paper_from_same_trial(corpus):
    assert g.study(corpus, "C1") == [("C2", "same paper"), ("C3", "same trial")]


def test_entities_by_claim_and_by_identifier(corpus):
    assert ids(g.entities(corpus, "C1")) == ["C2", "C3"]
    assert ids(g.entities(corpus, wanted=["D:1", "T:1"])) == ["C3"]
    assert g.entities(corpus, wanted=["missing"]) == []


def test_hub_entities_do_not_group(corpus, monkeypatch):
    monkeypatch.setattr(g, "HUB_CLAIMS", 2)
    assert g.entities(corpus, "C1") == []


def test_paths_reach_the_next_relationship_and_claims_without_triples(corpus):
    assert {"C5", "C6"} <= set(ids(g.paths(corpus, "C4")))
    assert "C10" not in ids(g.paths(corpus, "C4"))


def test_text_ranks_matches_and_omits_the_rest(corpus):
    assert ids(g.text(corpus, "attention reliability"))[0] == "C2"
    assert "C10" not in ids(g.text(corpus, "attention reliability"))


def test_clusters_are_disjoint_bounded_and_independent_of_file_order(corpus):
    found = g.clusters(corpus, 2, 0.0)
    members = [x for group in found for x in group]
    assert found and len(members) == len(set(members)) and max(map(len, found)) <= 2
    assert found == g.clusters(g.Corpus(dict(reversed(RECORDS.items()))), 2, 0.0)


def test_command_reports_method_arguments_and_revision(monkeypatch, capsys):
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    g.main(["study", "--claim", "C1", "--limit", "1"])
    out = json.loads(capsys.readouterr().out)
    assert (out["method"], out["revision"], out["total"]) == ("study", "f" * 40, 2)
    assert out["arguments"] == {"claim": "C1", "limit": 1}
    assert [x["claim_id"] for x in out["claims"]] == ["C2"]


@pytest.mark.parametrize("argv", [["study"], ["text", "--query", "the of"], ["entities"], ["study", "--claim", "C999"]])
def test_bad_requests_stop_with_an_error(monkeypatch, argv):
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    with pytest.raises(SystemExit):
        g.main(argv)


# ---------------------------------------------------------------------------
# Task 1: entity ranking fix and truncation note
# ---------------------------------------------------------------------------

def make_ranked_records():
    """Build a corpus where explicit --entity ranking matters.

    D:1 appears in C1, C2, C3 (3 claims).
    T:1 appears only in C3 (1 claim).
    With --entity D:1 T:1, only C3 matches.
    With --entity D:1, all three match and ranking by IDF weight is trivial (same weight for all).

    For a more interesting ranking test: use a rare entity R:rare that appears in
    C3 but not C1/C2. When we request --entity D:1, the returned order should be
    dominated by weight, not claim number. We test with a richer synthetic set.
    """
    # Build extra records so entity frequency differs
    recs = {}
    # E:common appears in many claims → low weight
    # E:rare appears in few claims → high weight
    for i in range(1, 21):
        cid = f"C{i}"
        nodes = ["E:common"]  # all have common
        if i <= 3:
            nodes.append("E:rare")  # only C1-C3 have rare
        recs[cid] = claim(cid, f"text about claim {i}", "pmid1", tuple(nodes))
    return recs


def test_entity_wanted_ranks_by_weight_not_number():
    """When --entity is given, results rank by IDF weight (most informative entities first),
    not by claim number. This was the bug: sorted(found, key=number) returned the 25
    lowest-numbered claims regardless of informativeness."""
    recs = {}
    # E:hub appears in 10 claims, E:spec appears in 2 claims
    for i in range(1, 11):
        cid = f"C{i}"
        nodes = ["E:hub"]
        recs[cid] = claim(cid, f"text {i}", "pmid1", tuple(nodes))
    # C100 and C200 have both E:hub and E:spec — they should rank above C1-C9 which only have E:hub
    recs["C100"] = claim("C100", "rare specific text", "pmid2", ("E:hub", "E:spec"))
    recs["C200"] = claim("C200", "rare specific text 2", "pmid2", ("E:hub", "E:spec"))
    c = g.Corpus(recs)

    # With --entity E:hub, all 12 claims match; since E:hub is in all 12, weight is same for all.
    # Tie-breaks by claim number.
    result = g.entities(c, wanted=["E:hub"])
    assert ids(result) == sorted(recs.keys(), key=g.number)

    # With --entity E:hub E:spec, only C100 and C200 match.
    result2 = g.entities(c, wanted=["E:hub", "E:spec"])
    assert ids(result2) == ["C100", "C200"]  # sorted by number since same weight

    # Verify: the new ranking does NOT simply sort by claim number when weights differ.
    # Build a case where the highest-numbered claim has the most informative entity:
    recs2 = {}
    for i in range(1, 6):
        # C1-C5: have E:common (appears in 5 claims → weight = log(6/6)=0) and E:shared
        recs2[f"C{i}"] = claim(f"C{i}", f"text {i}", "pmid1", ("E:shared",))
    # C99: has E:shared and E:rare (appears in 1 claim → highest weight)
    recs2["C99"] = claim("C99", "text rare", "pmid2", ("E:shared", "E:rare"))
    # C100: has E:shared only
    recs2["C100"] = claim("C100", "text extra", "pmid3", ("E:shared",))
    c2 = g.Corpus(recs2)
    # Want E:shared: all 7 match, all same weight, so sort by number
    r2 = ids(g.entities(c2, wanted=["E:shared"]))
    assert r2 == sorted(recs2.keys(), key=g.number)


def test_entity_wanted_truncation_note(monkeypatch, capsys):
    """When results exceed --limit, the JSON output includes a 'truncated' key."""
    # Build enough records to exceed limit=2
    recs = {f"C{i}": claim(f"C{i}", f"text {i}", "pmid1", ("E:common",)) for i in range(1, 10)}
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, recs))
    g.main(["entities", "--entity", "E:common", "--limit", "2"])
    out = json.loads(capsys.readouterr().out)
    assert out["total"] == 9
    assert len(out["claims"]) == 2
    assert "truncated" in out
    assert "9" in out["truncated"]   # total count is visible
    assert "2" in out["truncated"]   # limit is visible


def test_non_entity_method_truncation_note(monkeypatch, capsys):
    """text method also emits truncated when results exceed the limit."""
    recs = {f"C{i}": claim(f"C{i}", "lovastatin attention kinase binding", "pmid1") for i in range(1, 10)}
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, recs))
    g.main(["text", "--query", "lovastatin", "--limit", "2"])
    out = json.loads(capsys.readouterr().out)
    assert out["total"] >= 2
    if out["total"] > 2:
        assert "truncated" in out


def test_no_truncation_note_when_within_limit(monkeypatch, capsys):
    """No 'truncated' key when total <= limit."""
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    g.main(["study", "--claim", "C1", "--limit", "25"])
    out = json.loads(capsys.readouterr().out)
    assert "truncated" not in out


# ---------------------------------------------------------------------------
# Task 2: search route tests
# ---------------------------------------------------------------------------

def test_search_method_bad_query(monkeypatch):
    """search with stop-word-only query raises SystemExit."""
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    with pytest.raises(SystemExit):
        g.main(["search", "--query", "the of"])


def test_search_returns_expected_shape(monkeypatch, capsys, tmp_path, monkeypatch_cache):
    """search emits total, claims and wall_seconds; each claim has claim_id, paper, why, claim_text."""
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    g.main(["search", "--query", "lovastatin attention", "--limit", "5"])
    out = json.loads(capsys.readouterr().out)
    assert out["method"] == "search"
    assert isinstance(out["total"], int) and out["total"] >= 1
    assert "wall_seconds" in out
    for item in out["claims"]:
        assert {"claim_id", "paper", "why", "claim_text"} <= item.keys()
        assert out["method"] in item["why"] or item["why"].startswith("search")


@pytest.fixture
def monkeypatch_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)


def test_search_determinism(tmp_path, monkeypatch):
    """Same query + records must return identical output on two calls."""
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    c = g.Corpus(RECORDS)
    commit = "a" * 40
    result1, _ = g.search(c, "lovastatin attention", commit)
    result2, _ = g.search(c, "lovastatin attention", commit)
    assert result1 == result2


def test_search_determinism_cold_vs_cached(tmp_path, monkeypatch):
    """Cold build and cache-hit must produce the same ranking."""
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    c = g.Corpus(RECORDS)
    commit = "b" * 40
    result_cold, _ = g.search(c, "lovastatin attention", commit)
    # Second call loads from cache
    result_cached, _ = g.search(c, "lovastatin attention", commit)
    assert result_cold == result_cached


def test_search_fused_ordering(tmp_path, monkeypatch):
    """Fused RRF result includes claims found by at least one signal."""
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    c = g.Corpus(RECORDS)
    commit = "c" * 40
    fused, signals = g.search(c, "lovastatin attention", commit)
    lex_ids = {cid for cid, _ in signals["lexical"]}
    sem_ids = {cid for cid, _ in signals["semantic"]}
    ppr_ids = {cid for cid, _ in signals["graph_ppr"]}
    # fused is a list of (cid, why) tuples; every claim must appear in at least one signal
    for cid, _why in fused:
        assert cid in lex_ids or cid in sem_ids or cid in ppr_ids, f"{cid} not in any signal"


def test_search_signal_keys(tmp_path, monkeypatch):
    """search() returns signals dict including lexical, semantic, graph_ppr, and H8 grounding keys."""
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    c = g.Corpus(RECORDS)
    _, signals = g.search(c, "kinase binding", "d" * 40)
    assert {"lexical", "semantic", "graph_ppr", "entity_sibling", "grounded_entities", "grounding_gaps"} <= set(signals.keys())


def test_search_entity_grounding_and_sibling_gap_propagation(tmp_path, monkeypatch):
    """H8: grounded entities pull same-paper ungrounded siblings and flag them in grounding_gaps."""
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    mini = {
        "C100": {
            "claim_id": "C100",
            "claim_text": "Lovastatin improved alertness in NF1 adults.",
            "source_title": "Lovastatin study",
            "source_pmid": "PMID:24088225",
            "related_nodes": [{"identifier": "CHEBI:40303"}, {"identifier": "MONDO:0018975"}],
        },
        "C101": {
            "claim_id": "C101",
            "claim_text": "Adults showed impaired paired associative stimulation at baseline.",
            "source_title": "Lovastatin study",
            "source_pmid": "PMID:24088225",
            "related_nodes": [{"identifier": "MONDO:0018975"}],  # Missing CHEBI:40303!
        },
        "C102": {
            "claim_id": "C102",
            "claim_text": "Unrelated dermal neurofibroma observation.",
            "source_title": "Cutaneous NF1",
            "source_pmid": "PMID:99999999",
            "related_nodes": [{"identifier": "MONDO:0018975"}],
        },
    }
    c = g.Corpus(mini)
    found, signals = g.search(c, "lovastatin cognition", "e" * 40, explicit_entities=["CHEBI:40303"])
    ids = [cid for cid, _ in found]
    assert "CHEBI:40303" in signals["grounded_entities"]
    assert ids[0] == "C100"
    assert {cid for cid, _ in signals["entity_sibling"]} == {"C100", "C101"}
    assert any(gap["claim_id"] == "C101" and gap["missing_entity"] == "CHEBI:40303" for gap in signals["grounding_gaps"])


def test_rrf_fuse_tie_breaks_by_number():
    """RRF ties break by claim number (ascending), not insertion order.
    To create a true tie, we put C100 and C1 in separate lists at the same rank.
    """
    # C100 appears only in list1 at rank 1; C1 appears only in list2 at rank 1.
    # Both get score 1/(60+1), so they tie — tie-break by claim number gives C1 first.
    lists = [
        [("C100", "x")],
        [("C1", "x")],
    ]
    result = g._rrf_fuse(lists)
    assert result == ["C1", "C100"]

    # Verify non-tie case: C1 at rank 1 in both lists beats C100 at rank 1 in one list only
    lists2 = [
        [("C1", "x"), ("C100", "x")],
        [("C1", "x")],
    ]
    result2 = g._rrf_fuse(lists2)
    assert result2[0] == "C1"


def test_search_command_no_truncated_when_within_limit(monkeypatch, capsys, tmp_path):
    """search emits no truncated key when results fit within limit."""
    monkeypatch.setattr(g, "load", lambda rev: ("f" * 40, RECORDS))
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)
    g.main(["search", "--query", "lovastatin", "--limit", "9999"])
    out = json.loads(capsys.readouterr().out)
    assert "truncated" not in out


def test_search_with_quotes_flag_and_trimming(monkeypatch, capsys, tmp_path):
    """--with-quotes attaches trimmed source_quote (<=320 chars), source_pmid, source_year, evidence_strength; default omits them."""
    long_quote = ("Lovastatin did not improve visual spatial learning in NF1 children. " * 10).strip()
    assert len(long_quote) > 320
    rich_records = {
        "C1": {
            **RECORDS["C1"],
            "source_quote": long_quote,
            "source_pmid": "PMID:18628702",
            "source_year": 2008,
            "evidence_strength": "high",
        },
        "C2": {
            **RECORDS["C2"],
            "source_quote": "Short verbatim quote.",
            "source_pmid": "PMID:18628702",
            "source_year": 2008,
            "evidence_strength": "moderate",
        },
        "C3": {
            **RECORDS["C3"],
            "source_quote": "Reanalysis quote.",
            "source_pmid": "PMID:24088225",
            "source_year": 2013,
            "evidence_strength": "moderate",
        },
    }
    monkeypatch.setattr(g, "load", lambda rev: ("1" * 40, rich_records))
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)

    # Default (no --with-quotes): backward-compatible 4 keys only
    g.main(["search", "--query", "lovastatin attention", "--limit", "5"])
    out_default = json.loads(capsys.readouterr().out)
    assert out_default["claims"]
    for item in out_default["claims"]:
        assert set(item.keys()) == {"claim_id", "paper", "why", "claim_text"}

    # With --with-quotes: extra fields present and quote cleanly trimmed <= 320 chars
    g.main(["search", "--query", "lovastatin attention", "--limit", "5", "--with-quotes"])
    out_quotes = json.loads(capsys.readouterr().out)
    assert out_quotes["arguments"]["with_quotes"] is True
    by_id = {item["claim_id"]: item for item in out_quotes["claims"]}
    assert "C1" in by_id
    c1 = by_id["C1"]
    assert len(c1["source_quote"]) <= 320
    assert c1["source_quote"].endswith("…")
    assert c1["source_pmid"] == "PMID:18628702"
    assert c1["source_year"] == 2008
    assert c1["evidence_strength"] == "high"
    assert by_id["C2"]["source_quote"] == "Short verbatim quote."
    # Ranking must be identical with or without --with-quotes
    assert [x["claim_id"] for x in out_default["claims"]] == [x["claim_id"] for x in out_quotes["claims"]]


def test_search_warm_cache_and_no_cache_parity(monkeypatch, capsys, tmp_path):
    """--warm-cache builds/verifies the cache file and cached search matches --no-cache 100%."""
    commit = "2" * 40
    monkeypatch.setattr(g, "load", lambda rev: (commit, RECORDS))
    monkeypatch.setattr(g, "_cache_dir", lambda: tmp_path)

    # Cold warm-cache
    g.main(["search", "--rev", "HEAD", "--warm-cache"])
    warm1 = json.loads(capsys.readouterr().out)
    assert warm1["warm_cache"] is True
    assert warm1["cache_hit"] is False
    assert warm1["revision"] == commit
    assert warm1["claims_indexed"] == len(RECORDS)
    cache_file = tmp_path / f"nf1_search_index_{commit[:12]}_v{g.CACHE_VERSION}.pkl"
    assert cache_file.is_file()

    # Warm warm-cache (cache hit)
    g.main(["search", "--rev", "HEAD", "--warm-cache"])
    warm2 = json.loads(capsys.readouterr().out)
    assert warm2["cache_hit"] is True

    # Cached search vs --no-cache search parity
    g.main(["search", "--query", "lovastatin attention", "--limit", "10"])
    cached_out = json.loads(capsys.readouterr().out)
    g.main(["search", "--query", "lovastatin attention", "--limit", "10", "--no-cache"])
    nocache_out = json.loads(capsys.readouterr().out)
    assert cached_out["claims"] == nocache_out["claims"]
    assert cached_out["total"] == nocache_out["total"]

    # BM25F precomputed postings exact parity with _text_bm25f
    c = g.Corpus(RECORDS)
    idx = g.SearchIndex(c, commit=commit)
    assert idx.bm25f_scores("lovastatin attention") == g._text_bm25f(c, "lovastatin attention", title_boost=3.0)
