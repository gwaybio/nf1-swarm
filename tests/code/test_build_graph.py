"""scripts/build_graph.py, the part that needs no database: reading the claim files and planning the graph (DESIGN.md G1, G9).

The database half (replace, checks, --check) is rehearsed on a scratch Neo4j instance; see issue 218.
Run:  uv run --extra dev pytest tests/code/test_build_graph.py -q
"""
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_graph", ROOT / "scripts" / "build_graph.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)

ACCEPTED = sorted((ROOT / "claims" / "accepted").glob("*.json"))


def _copy_root(tmp_path, claim_ids):
    for sub in ("accepted", "rejected", "pending"):
        (tmp_path / "claims" / sub).mkdir(parents=True)
    for cid in claim_ids:
        shutil.copy(ROOT / "claims" / "accepted" / f"{cid}.json", tmp_path / "claims" / "accepted" / f"{cid}.json")
    shutil.copytree(ROOT / "knowledge_graph" / "seeds", tmp_path / "knowledge_graph" / "seeds")
    return tmp_path


def _first(predicate):
    return next(f.stem for f in ACCEPTED if predicate(json.loads(f.read_text())))


def test_the_plan_is_the_same_every_time():
    inp = B.load_inputs(ROOT, validate=False)
    assert B.make_plan(inp) == B.make_plan(inp)


def test_every_accepted_file_becomes_one_claim_with_a_link_for_each_related_node():
    plan = B.make_plan(B.load_inputs(ROOT, validate=False))
    files = [json.loads(f.read_text()) for f in ACCEPTED]
    assert [c["claim_id"] for c in plan["claims"]] == [j["claim_id"] for j in files]
    assert sum(len(c["links"]) for c in plan["claims"]) == sum(len(j["related_nodes"]) for j in files)


def test_summary_edges_are_the_distinct_triples_and_claim_only_claims_have_none():
    plan = B.make_plan(B.load_inputs(ROOT, validate=False))
    files = {j["claim_id"]: j for j in (json.loads(f.read_text()) for f in ACCEPTED)}
    keys = {(t["subject_id"], t["predicate"], t["object_id"], t.get("result_polarity") or "positive")
            for j in files.values() if (t := j.get("semantic_triple"))}
    assert {(e["subject"], e["predicate"], e["object"], e["polarity"]) for e in plan["edges"]} == keys
    on_edges = {cid for e in plan["edges"] for cid in e["claim_ids"]}
    assert on_edges == {cid for cid, j in files.items() if j.get("semantic_triple")}
    for e in plan["edges"]:
        assert e["claim_ids"] == sorted(e["claim_ids"])
        assert e["first_reported"] == min(files[c]["source_date"] for c in e["claim_ids"])


def test_claim_node_carries_only_schema_properties_and_no_flattened_triple():
    plan = B.make_plan(B.load_inputs(ROOT, validate=False))
    ns = B.load_inputs(ROOT, validate=False)["node_schemas"]["Claim"]
    allowed = set(ns["required"]) | set(ns["optional"])
    for c in plan["claims"]:
        assert set(c["props"]) <= allowed, c["claim_id"]
        assert not {"subject", "subject_id", "predicate", "object", "object_id", "result_polarity", "graph_representation"} & set(c["props"])
        assert isinstance(c["props"]["reinforced_by"], list) and isinstance(c["props"]["contradicted_by"], list)


def test_publication_keys_are_the_bare_pmid_and_doi():
    plan = B.make_plan(B.load_inputs(ROOT, validate=False))
    for pmid, p in plan["publications"].items():
        assert pmid.isdigit() and p["pmid"] == pmid
        assert "doi" not in p or not p["doi"].upper().startswith("DOI:")


def test_literature_history_fills_reinforced_by_and_contradicted_by(tmp_path):
    cid = _first(lambda j: True)
    root = _copy_root(tmp_path, [cid])
    f = root / "claims" / "accepted" / f"{cid}.json"
    j = json.loads(f.read_text())
    j["literature_history"] = [{"event": "reinforced_by", "pmid": "PMID:11", "date": "2020-01-01"},
                               {"event": "contradicted_by", "pmid": "PMID:22", "date": "2021-01-01"},
                               {"event": "reinforced_by", "pmid": "PMID:33", "date": "2022-01-01"}]
    f.write_text(json.dumps(j))
    plan = B.make_plan(B.load_inputs(root, validate=False))
    assert plan["claims"][0]["props"]["reinforced_by"] == ["PMID:11", "PMID:33"]
    assert plan["claims"][0]["props"]["contradicted_by"] == ["PMID:22"]


def test_a_claim_that_is_not_accepted_stops_the_build(tmp_path):
    cid = _first(lambda j: True)
    root = _copy_root(tmp_path, [cid])
    f = root / "claims" / "accepted" / f"{cid}.json"
    j = json.loads(f.read_text()); j["status"] = "pending"; f.write_text(json.dumps(j))
    with pytest.raises(B.BuildError, match="only accepted claims"):
        B.load_inputs(root, validate=False)


def test_a_triple_whose_subject_is_not_linked_stops_the_build(tmp_path):
    cid = _first(lambda j: j.get("semantic_triple"))
    root = _copy_root(tmp_path, [cid])
    f = root / "claims" / "accepted" / f"{cid}.json"
    j = json.loads(f.read_text())
    for r in j["related_nodes"]:
        if r["edge_type"] == "HAS_SUBJECT":
            r["edge_type"] = "HAS_OBJECT"
    f.write_text(json.dumps(j))
    with pytest.raises(B.BuildError, match="HAS_SUBJECT"):
        B.make_plan(B.load_inputs(root, validate=False))


def test_an_identifier_with_two_labels_stops_the_build(tmp_path):
    ids = [f.stem for f in ACCEPTED[:2]]
    root = _copy_root(tmp_path, ids)
    a = json.loads((root / "claims" / "accepted" / f"{ids[0]}.json").read_text())
    f = root / "claims" / "accepted" / f"{ids[1]}.json"
    b = json.loads(f.read_text())
    b["related_nodes"].append({"label": "Pathway" if a["related_nodes"][0]["label"] != "Pathway" else "Gene",
                               "identifier": a["related_nodes"][0]["identifier"], "edge_type": "HAS_OBJECT"})
    f.write_text(json.dumps(b))
    with pytest.raises(B.BuildError, match="elsewhere"):
        B.make_plan(B.load_inputs(root, validate=False))


def test_counter_floor_reads_file_names_and_id_fields_never_free_text(tmp_path):
    root = _copy_root(tmp_path, [])
    acc = root / "claims" / "accepted"
    # a claim whose text and related nodes mention NCIT:C9030 and a made-up R9999 must not raise the floors
    (acc / "C0007.json").write_text(json.dumps({"claim_id": "C0007", "claim_text": "MPNST (NCIT:C9030), see R9999",
                                                "related_nodes": [{"identifier": "NCIT:C9030"}]}))
    (root / "claims" / "rejected" / "R0003.json").write_text(json.dumps({"claim_id": "C0012", "notes": "C9030 R9998"}))
    (root / "claims" / "pending" / "pending_ab12.json").write_text(json.dumps({"claim_id": None, "resurrected_from": "R0004", "claim_text": "NCIT:C9030"}))
    assert B.counter_floor(root) == {"claim_id": 12, "rejection_id": 4}
    # a claim id field with no matching file name still counts; so does a file name with no field
    (acc / "C0020.json").write_text("{}")
    (acc / "C0030_other.json").write_text(json.dumps({"claim_id": "C0031"}))
    assert B.counter_floor(root)["claim_id"] == 31


def test_counter_floor_handles_five_and_more_digits_and_ignores_three_digit_ids(tmp_path):
    root = _copy_root(tmp_path, [])
    acc = root / "claims" / "accepted"
    rej = root / "claims" / "rejected"
    pend = root / "claims" / "pending"
    (acc / "C001.json").write_text(json.dumps({"claim_id": "C001"}))
    (rej / "R123.json").write_text(json.dumps({"claim_id": "R123"}))
    assert B.counter_floor(root) == {"claim_id": 0, "rejection_id": 0}
    (acc / "C10000.json").write_text(json.dumps({"claim_id": "C10000", "claim_text": "See C9999999"}))
    (rej / "R10000.json").write_text(json.dumps({"claim_id": "R10000"}))
    (pend / "pending_ab12cd34.json").write_text(json.dumps({"claim_id": None, "resurrected_from": "R10005"}))
    assert B.counter_floor(root) == {"claim_id": 10000, "rejection_id": 10005}
    (acc / "C1234567.json").write_text(json.dumps({"claim_id": "C1234567"}))
    assert B.counter_floor(root) == {"claim_id": 1234567, "rejection_id": 10005}


def test_counter_floor_on_the_real_claim_files_ignores_ncit_c9030():
    import re
    top = B.counter_floor(ROOT)
    pat = re.compile(r"C([0-9]{4,})")
    on_disk = max(
        int(m.group(1))
        for f in (ROOT / "claims").glob("*/*.json")
        if (m := pat.fullmatch(f.stem))
    )
    assert top["claim_id"] >= on_disk, top
    if on_disk < 9000:
        assert top["claim_id"] < 9000, top


def test_names_come_only_from_non_empty_rows_of_the_table(tmp_path):
    root = _copy_root(tmp_path, [])
    (root / "knowledge_graph" / "seeds" / "entity_names.csv").write_text("id,label,name\nHP:1,Phenotype,\nHP:2,Phenotype,Tall stature\n")
    assert B.load_inputs(root, validate=False)["names"] == {"HP:2": "Tall stature"}


def test_apply_on_the_live_port_stops_before_any_connection(monkeypatch):
    """--apply against bolt port 7687 needs NF1_BUILD_LIVE=1, and the refusal happens before the driver is created."""
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.delenv("NF1_BUILD_LIVE", raising=False)
    monkeypatch.setattr(B, "make_plan", lambda inp: {})
    monkeypatch.setattr(B, "load_inputs", lambda: {})
    monkeypatch.setattr(B, "connect", lambda: (_ for _ in ()).throw(AssertionError("connected")))
    with pytest.raises(SystemExit, match="NF1_BUILD_LIVE"):
        B.main(["--apply"])


def test_connect_without_a_uri_stops_before_creating_a_driver(monkeypatch):
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.setenv("NEO4J_PASSWORD", "unused")
    with pytest.raises(SystemExit, match="NEO4J_URI is not set"):
        B.connect()


def test_no_uri_means_no_connection_even_for_a_dry_run(monkeypatch):
    """With NEO4J_URI unset a plain run touches no database: there is no default pointing at the live graph."""
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.setattr(B, "make_plan", lambda inp: {})
    monkeypatch.setattr(B, "load_inputs", lambda: {})
    monkeypatch.setattr(B, "connect", lambda: (_ for _ in ()).throw(AssertionError("connected")))
    for argv in ([], ["--check"], ["--apply"]):
        with pytest.raises(SystemExit, match="NEO4J_URI is not set"):
            B.main(argv)


def test_every_edge_between_entities_is_stamped_positive_when_it_has_no_polarity():
    src = (ROOT / "scripts" / "build_graph.py").read_text()
    assert "r.result_polarity IS NULL SET r.result_polarity = 'positive'" in src


def test_schema_only_runs_alone_and_on_the_live_port_needs_the_live_flag(monkeypatch):
    monkeypatch.setattr(B, "make_plan", lambda inp: {})
    monkeypatch.setattr(B, "load_inputs", lambda: {})
    monkeypatch.setattr(B, "connect", lambda: (_ for _ in ()).throw(AssertionError("connected")))
    for extra in ("--apply", "--schema", "--check"):
        with pytest.raises(SystemExit):
            B.main(["--schema-only", extra])
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.delenv("NF1_BUILD_LIVE", raising=False)
    with pytest.raises(SystemExit, match="NF1_BUILD_LIVE"):
        B.main(["--schema-only"])
    monkeypatch.delenv("NEO4J_URI")
    with pytest.raises(SystemExit, match="NEO4J_URI is not set"):
        B.main(["--schema-only"])


def test_schema_only_runs_every_schema_statement_and_reports_the_difference(monkeypatch, capsys):
    class FakeSession:
        def __init__(self): self.ran, self.names = [], [{"a", "old"}, {"a", "new"}]
        def run(self, q, **k):
            self.ran.append(q)
            outer = self
            class R:
                def consume(self): return None
                def data(self):
                    kind = "constraints" if "CONSTRAINTS" in q else "indexes"
                    return [{"name": n} for n in outer.names[0 if not any(x.startswith(("DROP", "CREATE")) for x in outer.ran) else 1]]
            return R()
        def __enter__(self): return self
        def __exit__(self, *a): return False
    sess = FakeSession()
    class FakeDriver:
        def session(self): return sess
    monkeypatch.setattr(B, "make_plan", lambda inp: {})
    monkeypatch.setattr(B, "load_inputs", lambda: {})
    monkeypatch.setattr(B, "connect", lambda: (FakeDriver(), "bolt://scratch:7688"))
    monkeypatch.setenv("NEO4J_URI", "bolt://scratch:7688")
    assert B.main(["--schema-only"]) == 0
    stmts = [st for f in sorted((ROOT / "knowledge_graph" / "schema").glob("*.cypher")) for st in B.split_statements(f)]
    assert [q for q in sess.ran if q.startswith(("DROP", "CREATE"))] == stmts
    out = capsys.readouterr().out
    assert "dropped: ['old']" in out and "created: ['new']" in out and "kept:    ['a']" in out
    assert not any("MATCH (n)" in q or "DETACH" in q for q in sess.ran)
