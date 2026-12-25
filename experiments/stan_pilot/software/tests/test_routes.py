"""The four retrieval routes on a small synthetic corpus: ranking rules, labels, hubs, tie breaking, determinism."""
from fixtures import build_records, claim, make_corpus
from routes import route_entities, route_paths, route_source_study, route_text


def test_source_study_labels_and_order():
    r = route_source_study(make_corpus(), "C1", set())
    assert r.ids() == ["C2", "C3", "C4"]
    assert [b["basis"] for _, b in r.ranked] == ["same_source", "same_source", "same_study"]
    assert r.ranked[0][1]["shared_entities"] == 2 and r.notes["seed_trial_ids"] == ["NCT00000001"]


def test_source_and_study_stay_distinct():
    # C4 is a different publication: it is nominated only through the registry id, never as same_source
    r = dict(route_source_study(make_corpus(), "C1", set()).ranked)
    assert r["C4"]["basis"] == "same_study"


def test_entities_rank_specific_before_broad_and_exclude_seed():
    r = route_entities(make_corpus(), "C1", set())
    assert r.ids() == ["C2", "C5", "C6", "C3", "C4", "C10", "C11"]       # two shared, then the rarer entity, then the broader
    assert "C1" not in r.ids() and r.ranked[0][1]["shared_entities"] == ["D:drug", "D:pn"]


def test_entities_hub_is_ignored_and_logged():
    r = route_entities(make_corpus(), "C1", set(), overrides={"hub_max": 5})
    assert r.ids() == ["C2", "C5", "C6"] and r.notes["ignored_hubs"] == {"D:drug": 6}


def test_entities_all_hub_seed_is_an_empty_result_with_a_reason():
    r = route_entities(make_corpus(), "C9", set(), overrides={"hub_max": 2})
    assert r.ranked == [] and r.notes["empty_reason"] == "seed has no specific entity"


def test_paths_spread_over_edges_and_restate_last():
    r = route_paths(make_corpus(), "C1", set())
    assert r.ids() == ["C5", "C3", "C11", "C2"]
    kinds = {c: b["kind"] for c, b in r.ranked}
    assert kinds["C11"] == "claim_only" and kinds["C3"] == "triple"      # claim-only evidence is eligible
    assert dict(r.ranked)["C2"]["hop"] == 0 and r.ids()[-1] == "C2"       # the seed's own relation comes last


def test_paths_do_not_traverse_hubs():
    r = route_paths(make_corpus(), "C1", set(), overrides={"hub_max_degree": 1})
    assert r.ranked == [] and "empty_reason" in r.notes and r.notes["ignored_hubs"]


def test_paths_without_a_triple_graph_neighbour_is_sparse_not_an_error():
    assert route_paths(make_corpus(), "C7", set()).ranked == []


def test_text_ranks_by_question_and_excludes_seed():
    r = route_text(make_corpus(), "C1", set(), "selumetinib plexiform neurofibromas")
    assert "C1" not in r.ids() and set(r.ids()[:3]) == {"C2", "C3", "C6"} and all(b["bm25"] > 0 for _, b in r.ranked)


def test_text_ties_break_on_claim_number():
    recs = {c: claim(n, "identical wording about tumour volume", f"PMID:{n}") for n, c in ((5, "C5"), (3, "C3"), (4, "C4"), (1, "C1"))}
    r = route_text(make_corpus(recs), "C1", set(), "tumour volume")
    assert r.ids() == ["C3", "C4", "C5"]


def test_text_question_without_terms_is_empty_with_reason():
    r = route_text(make_corpus(), "C1", set(), "what is the of")
    assert r.ranked == [] and r.notes["empty_reason"]


def test_exclusion_set_is_honoured_by_every_route():
    c = make_corpus()
    for fn in (route_source_study, route_entities, route_paths):
        assert "C2" not in fn(c, "C1", {"C2"}).ids()
    assert "C2" not in route_text(c, "C1", {"C2"}, "selumetinib").ids()


def test_rankings_do_not_depend_on_load_order():
    recs = build_records()
    forward, backward = make_corpus(recs), make_corpus(dict(reversed(list(recs.items()))))
    for fn, extra in ((route_source_study, ""), (route_entities, ""), (route_paths, ""), (route_text, "selumetinib pain plexiform")):
        for seed in ("C1", "C3", "C11"):
            assert fn(forward, seed, set(), extra).ranked == fn(backward, seed, set(), extra).ranked
