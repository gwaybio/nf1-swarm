"""Unit and integration tests for scripts/mcp_oracle.py (issue #1674).

Run:
  uv run --extra dev --extra ladybug --extra mcp pytest tests/test_mcp_oracle.py -q
"""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("mcp_oracle", ROOT / "scripts" / "mcp_oracle.py")
MO = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MO)

_lb_spec = importlib.util.spec_from_file_location("build_ladybug_for_mcp", ROOT / "scripts" / "build_ladybug.py")
BL = importlib.util.module_from_spec(_lb_spec)
_lb_spec.loader.exec_module(BL)

ACCEPTED = sorted((ROOT / "claims" / "accepted").glob("*.json"))


# --------------------------------------------------------------------------------------
# Pure unit tests (run even without optional ladybug / mcp extras)
# --------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "query",
    [
        "MATCH (g:Gene {symbol: 'NF1'}) RETURN g.id, g.symbol",
        "MATCH (c:Claim) WHERE c.claim_text CONTAINS 'SET domain' RETURN c.claim_id LIMIT 5",
        "MATCH (c:Claim) /* DELETE comment */ RETURN count(c)",
        "CALL show_tables() RETURN name, type",
        "CALL QUERY_FTS_INDEX('Claim', 'claim_text_idx', 'selumetinib') RETURN node.claim_id, score LIMIT 5",
    ],
)
def test_validate_readonly_cypher_allows_safe_reads(query: str):
    assert MO.validate_readonly_cypher(query) == query.rstrip(";").strip()


@pytest.mark.parametrize(
    "query",
    [
        "",
        "   ",
        "CREATE (n:Gene {id: 'NCBIGene:1'})",
        "MATCH (n:Gene) SET n.symbol = 'X'",
        "MATCH (n:Gene) DELETE n",
        "MATCH (n:Gene) DETACH DELETE n",
        "MERGE (n:Gene {id: 'NCBIGene:1'})",
        "MATCH (n:Gene) REMOVE n.symbol",
        "DROP TABLE Gene",
        "ALTER TABLE Gene ADD foo STRING",
        "COPY Gene FROM '/tmp/x.csv'",
        "LOAD fts",
        "INSTALL fts",
        "ATTACH '/tmp/x.lbug'",
        "CALL CREATE_FTS_INDEX('Claim', 'idx', ['claim_text'])",
        "CALL apoc.lock.nodes([])",
        "MATCH (n) RETURN n; MATCH (m) RETURN m",
    ],
)
def test_validate_readonly_cypher_rejects_writes_and_ddl(query: str):
    with pytest.raises(MO.ReadOnlyViolationError):
        MO.validate_readonly_cypher(query)


def test_load_governance_schema_is_dynamic():
    schema = MO.load_governance_schema(ROOT)
    assert "Gene" in schema["entity_labels"]
    assert "Drug" in schema["entity_labels"]
    assert "Claim" not in schema["entity_labels"]
    assert "TREATS" in schema["bio_predicates"]
    assert "INHIBITS" in schema["bio_predicates"]
    assert "claim_text" in schema["claim_properties"]["required"]


def test_neo4j_backend_requires_env_vars_and_uses_execute_read(monkeypatch):
    schema = MO.load_governance_schema(ROOT)
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="NEO4J_URI and NEO4J_PASSWORD"):
        MO.Neo4jBackend(schema=schema)

    # Mock Neo4j driver verifying execute_read() is called (never execute_write)
    calls: list[str] = []

    class _FakeResult:
        def __init__(self, data):
            self._data = data

        def data(self):
            return self._data

    class _FakeTx:
        def run(self, query, **params):
            calls.append(query)
            return _FakeResult([{"id": "NCBIGene:4763", "symbol": "NF1"}])

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute_read(self, fn):
            return fn(_FakeTx())

        def execute_write(self, fn):
            raise AssertionError("Neo4jBackend must never call execute_write")

    class _FakeDriver:
        def session(self):
            return _FakeSession()

        def close(self):
            pass

    backend = MO.Neo4jBackend(schema=schema, driver=_FakeDriver())
    res = backend.run_cypher_readonly("MATCH (g:Gene {symbol: 'NF1'}) RETURN g.id AS id, g.symbol AS symbol")
    assert res["row_count"] == 1
    assert res["rows"][0]["id"] == "NCBIGene:4763"
    assert len(calls) == 1

    with pytest.raises(MO.ReadOnlyViolationError):
        backend.run_cypher_readonly("CREATE (n:Gene {id: 'NCBIGene:999'})")


# --------------------------------------------------------------------------------------
# LadybugDB integration tests (fixture .lbug with --fts)
# --------------------------------------------------------------------------------------
def _pick_fixture_claims() -> list[str]:
    picked: list[str] = []
    seen_years: set[int] = set()
    for f in ACCEPTED:
        j = json.loads(f.read_text(encoding="utf-8"))
        yr = j.get("source_year")
        if yr and yr not in seen_years and len(picked) < 8:
            seen_years.add(int(yr))
            picked.append(f.stem)
        if len(picked) >= 8:
            break
    assert len(picked) >= 5
    return picked


@pytest.fixture(scope="module")
def oracle_fixture(tmp_path_factory):
    pytest.importorskip("ladybug")
    tmp = tmp_path_factory.mktemp("mcp_oracle_fixture")
    for sub in ("accepted", "rejected", "pending"):
        (tmp / "claims" / sub).mkdir(parents=True)
    for cid in _pick_fixture_claims():
        shutil.copy(ROOT / "claims" / "accepted" / f"{cid}.json", tmp / "claims" / "accepted" / f"{cid}.json")
    shutil.copytree(ROOT / "knowledge-graph" / "seeds", tmp / "knowledge-graph" / "seeds")

    db_path = tmp / "fixture.lbug"
    res = BL.build_database(db_path, root=tmp, validate=False, fts=True)
    assert res["ok"] is True

    service = MO.build_service(
        backend="ladybug",
        db=db_path,
        root=ROOT,
        claims_dir=tmp / "claims" / "accepted",
    )
    yield service, tmp, res
    service.backend.close()


def test_resolve_entity_exact_synonym_and_label_filter(oracle_fixture):
    service, _tmp, _res = oracle_fixture

    r_nf1 = service.resolve_entity("NF1", label="Gene", allow_online_lookup=False)
    assert r_nf1["count"] >= 1
    assert r_nf1["matches"][0]["curie"] == "NCBIGene:4763"

    # Abbreviation synonym expansion: "pNF" -> Plexiform neurofibroma
    r_pnf = service.resolve_entity("pNF", allow_online_lookup=False)
    assert any("plexiform neurofibroma" in m["name"].lower() for m in r_pnf["matches"])

    # Invalid label returns clean error dict
    r_bad = service.resolve_entity("NF1", label="NotALabel", allow_online_lookup=False)
    assert "error" in r_bad and r_bad["matches"] == []


def test_resolve_entity_sri_name_resolver_synonym_fallback_and_offline_resilience(oracle_fixture, monkeypatch):
    service, _tmp, _res = oracle_fixture

    # "Koselugo" is not in the local Drug.name column ("Selumetinib"), so SRI Name Resolver maps it to CHEBI:90227
    monkeypatch.setattr(MO, "sri_name_lookup", lambda q, limit=10, timeout=3.0: ["CHEBI:90227", "CHEBI:99999999"])
    res = service.resolve_entity("Koselugo", label="Drug", allow_online_lookup=True)
    assert res["count"] == 1
    assert res["matches"][0]["curie"] == "CHEBI:90227"
    assert res["matches"][0]["name"] == "Selumetinib"
    assert res["matches"][0]["resolved_via"] == "sri_name_resolver"

    # Offline resilience: network failure in requests.get silently returns [] and does not crash resolve_entity
    def _boom(*args, **kwargs):
        raise OSError("network unreachable")

    monkeypatch.setattr(MO.requests, "get", _boom)
    monkeypatch.undo()  # restore real sri_name_lookup, then patch requests.get
    monkeypatch.setattr(MO.requests, "get", _boom)
    res_offline = service.resolve_entity("Koselugo", label="Drug", allow_online_lookup=True)
    assert res_offline["count"] == 0
    assert res_offline["matches"] == []


def test_search_claims_fts_strength_temporal_and_quote(oracle_fixture):
    service, tmp, _res = oracle_fixture
    first_claim = json.loads(sorted((tmp / "claims" / "accepted").glob("*.json"))[0].read_text(encoding="utf-8"))
    token = next(
        w.strip(".,;:()") for w in first_claim["claim_text"].split()
        if len(w.strip(".,;:()")) >= 5 and w.strip(".,;:()").isalpha()
    )

    res = service.search_claims(token, limit=10)
    assert res["count"] >= 1
    top = res["claims"][0]
    for key in ("claim_id", "claim_text", "evidence_strength", "evidence_type", "source_pmid", "source_date", "source_quote", "reinforced_by", "contradicted_by"):
        assert key in top
    assert top["source_quote"] is not None

    # Temporal filter: year 1900 excludes all modern claims
    empty = service.search_claims(token, as_of_year=1900)
    assert empty["count"] == 0

    # Strength filter: min_strength=6 excludes all claims (max strength is 5)
    too_strong = service.search_claims(token, min_strength=6)
    assert too_strong["count"] == 0


def test_get_entity_neighborhood_returns_summary_edges_and_claims(oracle_fixture):
    service, _tmp, _res = oracle_fixture

    # Seed Selumetinib has INHIBITS -> MAP2K1 and TREATS -> Plexiform neurofibroma
    nb = service.get_entity_neighborhood("CHEBI:90227")
    assert nb["found"] is True
    assert nb["entity"]["name"] == "Selumetinib"
    preds = {e["predicate"] for e in nb["summary_edges"]}
    assert "TREATS" in preds and "INHIBITS" in preds

    # Temporal filter before 2025 excludes Mirdametinib's 2025-02-11 FDA approval seed TREATS edge
    nb_mir_2024 = service.get_entity_neighborhood("CHEBI:88249", as_of_year=2024)
    assert not any(e["predicate"] == "TREATS" and e["approval_date"] == "2025-02-11" for e in nb_mir_2024["summary_edges"])
    nb_mir_2025 = service.get_entity_neighborhood("CHEBI:88249", as_of_year=2025)
    assert any(e["predicate"] == "TREATS" and e["approval_date"] == "2025-02-11" for e in nb_mir_2025["summary_edges"])

    missing = service.get_entity_neighborhood("NCBIGene:999999999")
    assert missing["found"] is False


def test_find_paths_bounded_multi_hop(oracle_fixture):
    service, _tmp, _res = oracle_fixture

    # Seed chain: NF1 (NCBIGene:4763) -[:ENCODES]-> Neurofibromin (UniProtKB:P21359) -[:INHIBITS]-> HRAS (UniProtKB:P01112)
    res = service.find_paths("NCBIGene:4763", "UniProtKB:P01112", max_hops=3, limit=5)
    assert res["count"] >= 1
    assert res["paths"][0]["hops"] == 2
    assert [s["predicate"] for s in res["paths"][0]["steps"]] == ["ENCODES", "INHIBITS"]

    # max_hops is clamped to 1..4
    clamped = service.find_paths("NCBIGene:4763", "UniProtKB:P01112", max_hops=99)
    assert clamped["max_hops"] == 4


def test_get_schema_and_run_cypher_readonly(oracle_fixture):
    service, _tmp, _res = oracle_fixture

    schema = service.get_schema()
    assert schema["backend"] == "ladybug"
    assert schema["live_counts"]["fts_enabled"] is True
    assert schema["live_counts"]["total_nodes"] > 0
    assert "Gene" in schema["entity_labels"]
    assert "TREATS" in schema["bio_predicates"]

    q = service.run_cypher_readonly("MATCH (g:Gene {symbol: 'NF1'}) RETURN g.id AS id, g.symbol AS symbol", limit=5)
    assert q["row_count"] == 1
    assert q["rows"][0]["id"] == "NCBIGene:4763"
    assert q["truncated"] is False

    with pytest.raises(MO.ReadOnlyViolationError):
        service.run_cypher_readonly("CREATE (:Gene {id: 'NCBIGene:1', symbol: 'FAKE'})")


def test_fastmcp_registers_all_eleven_tools(oracle_fixture):
    pytest.importorskip("mcp")
    service, _tmp, _res = oracle_fixture
    mcp = MO.create_mcp_server(service)
    tool_names = set(mcp._tool_manager._tools.keys())
    assert tool_names == {
        "resolve_entity",
        "search_claims",
        "get_entity_neighborhood",
        "find_paths",
        "get_schema",
        "run_cypher_readonly",
        "list_assertions",
        "get_assertion",
        "get_assertions_for_entity",
        "get_dependent_assertions",
        "search_claims_rrf",
    }


def test_source_metadata_keeps_assay_separate_from_grade(tmp_path):
    (tmp_path / "C1.json").write_text(json.dumps({"source_quote": "a", "assay": "MRI", "notes": "x"}))
    assert MO._source_metadata(tmp_path, "C1") == {"source_quote": "a", "assay": "MRI"}
    assert MO._source_metadata(tmp_path, "C2") == {"source_quote": None, "assay": None}


def test_assertions_tools_empty_when_no_assertions_loaded(oracle_fixture):
    """When a .lbug database has 0 assertions (no Assertion table), all Assertion tools return clean empty results."""
    service, _tmp, _res = oracle_fixture
    assert service.list_assertions() == {
        "filters": {"verdict": None, "status": "accepted"},
        "count": 0,
        "assertions": [],
    }
    assert service.get_assertion("A0001")["found"] is False
    assert service.get_assertions_for_entity("CHEBI:90227")["count"] == 0
    assert service.get_dependent_assertions("C0013")["count"] == 0


# --------------------------------------------------------------------------------------
# Assertion MCP tools & LadybugDB <-> Neo4j parity tests (real A0001-A0005 + claim-only)
# --------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def assertions_oracle_fixture(tmp_path_factory):
    """Build a real .lbug containing A0001-A0005 and all their cited claims (triple + claim-only)."""
    pytest.importorskip("ladybug")
    tmp = tmp_path_factory.mktemp("mcp_assertions_fixture")
    for sub in ("accepted", "rejected", "pending"):
        (tmp / "claims" / sub).mkdir(parents=True)
    (tmp / "assertions" / "accepted").mkdir(parents=True)
    shutil.copytree(ROOT / "knowledge-graph" / "seeds", tmp / "knowledge-graph" / "seeds")

    assertion_files = sorted((ROOT / "assertions" / "accepted").glob("A*.json"))
    assert len(assertion_files) >= 5, "Expected A0001-A0005 in assertions/accepted/"
    cited_cids: set[str] = set()
    for af in assertion_files:
        shutil.copy(af, tmp / "assertions" / "accepted" / af.name)
        data = json.loads(af.read_text(encoding="utf-8"))
        for item in data.get("argument") or []:
            cited_cids.add(item["claim_id"])

    claim_only_cid = None
    claim_only_entity = None
    for cid in sorted(cited_cids):
        src = ROOT / "claims" / "accepted" / f"{cid}.json"
        if src.exists():
            shutil.copy(src, tmp / "claims" / "accepted" / f"{cid}.json")
            if claim_only_cid is None:
                cdata = json.loads(src.read_text(encoding="utf-8"))
                if not cdata.get("semantic_triple") and cdata.get("related_nodes"):
                    claim_only_cid = cid
                    claim_only_entity = cdata["related_nodes"][0]["identifier"]

    assert claim_only_cid is not None and claim_only_entity is not None

    db_path = tmp / "assertions_fixture.lbug"
    res = BL.build_database(db_path, root=tmp, validate=False, fts=False)
    assert res["ok"] is True
    assert len(res["checks"]) == 14
    assert all(ok for _, ok, _ in res["checks"])
    assert res["rep"]["assertions"]["assertions"] == len(assertion_files)

    lb_service = MO.build_service(
        backend="ladybug",
        db=db_path,
        root=ROOT,
        claims_dir=tmp / "claims" / "accepted",
    )

    # Wrap the live LadybugDB connection in a read-only fake Neo4j driver so Neo4jBackend executes
    # its exact paired Cypher queries via execute_read() and we verify byte-for-byte parity.
    class _FakeNeo4jResult:
        def __init__(self, rows):
            self._rows = rows

        def data(self):
            return self._rows

    class _FakeNeo4jTx:
        def __init__(self, lb_backend):
            self._lb = lb_backend

        def run(self, query, **params):
            return _FakeNeo4jResult(self._lb._rows(query, params))

    class _FakeNeo4jSession:
        def __init__(self, lb_backend):
            self._lb = lb_backend

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute_read(self, fn):
            return fn(_FakeNeo4jTx(self._lb))

        def execute_write(self, fn):
            raise AssertionError("Neo4jBackend must never call execute_write")

    class _FakeNeo4jDriver:
        def __init__(self, lb_backend):
            self._lb = lb_backend

        def session(self):
            return _FakeNeo4jSession(self._lb)

        def close(self):
            pass

    schema = MO.load_governance_schema(ROOT)
    neo4j_backend = MO.Neo4jBackend(schema=schema, driver=_FakeNeo4jDriver(lb_service.backend))
    neo4j_service = MO.NF1OracleService(
        backend=neo4j_backend,
        schema=schema,
        claims_dir=tmp / "claims" / "accepted",
        root=ROOT,
    )

    yield lb_service, neo4j_service, claim_only_cid, claim_only_entity
    lb_service.backend.close()
    neo4j_service.backend.close()


def test_list_assertions_ladybug_neo4j_parity(assertions_oracle_fixture):
    lb_svc, n4j_svc, _co_cid, _co_ent = assertions_oracle_fixture

    lb_all = lb_svc.list_assertions(limit=25)
    n4j_all = n4j_svc.list_assertions(limit=25)
    assert lb_all == n4j_all
    assert lb_all["count"] >= 5
    aids = [a["assertion_id"] for a in lb_all["assertions"]]
    for expected in ("A0001", "A0002", "A0003", "A0004", "A0005"):
        assert expected in aids

    # Verdict filter parity
    lb_conf = lb_svc.list_assertions(verdict="conflicting")
    n4j_conf = n4j_svc.list_assertions(verdict="conflicting")
    assert lb_conf == n4j_conf
    assert lb_conf["count"] >= 1
    assert all(a["verdict"] == "conflicting" for a in lb_conf["assertions"])

    # Limit clamping
    lb_lim = lb_svc.list_assertions(limit=2)
    n4j_lim = n4j_svc.list_assertions(limit=2)
    assert lb_lim == n4j_lim
    assert lb_lim["count"] == 2


def test_get_assertion_returns_properties_and_evidence_with_parity(assertions_oracle_fixture):
    lb_svc, n4j_svc, _co_cid, _co_ent = assertions_oracle_fixture

    lb_a1 = lb_svc.get_assertion("A0001")
    n4j_a1 = n4j_svc.get_assertion("A0001")
    assert lb_a1 == n4j_a1
    assert lb_a1["found"] is True
    assert lb_a1["assertion"]["assertion_id"] == "A0001"
    assert lb_a1["assertion"]["verdict"] == "supported"
    assert lb_a1["assertion"]["status"] == "accepted"
    assert lb_a1["evidence_count"] >= 1
    first_ev = lb_a1["evidence"][0]
    assert set(first_ev.keys()) == {"claim_id", "role", "contribution", "pmid"}
    assert first_ev["pmid"].startswith("PMID:")
    assert first_ev["contribution"]

    # Missing assertion
    assert lb_svc.get_assertion("A9999") == n4j_svc.get_assertion("A9999")
    assert lb_svc.get_assertion("A9999")["found"] is False


def test_get_assertions_for_entity_covers_claim_only_and_parity(assertions_oracle_fixture):
    lb_svc, n4j_svc, claim_only_cid, claim_only_entity = assertions_oracle_fixture

    lb_res = lb_svc.get_assertions_for_entity(claim_only_entity)
    n4j_res = n4j_svc.get_assertions_for_entity(claim_only_entity)
    assert lb_res == n4j_res
    assert lb_res["count"] >= 1
    assert any(r["claim_id"] == claim_only_cid for r in lb_res["assertions"])
    assert len(lb_res["assertion_ids"]) >= 1

    # Also test Selumetinib (CHEBI:90227) which underpins A0001
    lb_sel = lb_svc.get_assertions_for_entity("CHEBI:90227")
    n4j_sel = n4j_svc.get_assertions_for_entity("CHEBI:90227")
    assert lb_sel == n4j_sel
    assert "A0001" in lb_sel["assertion_ids"]


def test_get_dependent_assertions_reverse_lookup_and_parity(assertions_oracle_fixture):
    lb_svc, n4j_svc, claim_only_cid, _co_ent = assertions_oracle_fixture

    lb_dep = lb_svc.get_dependent_assertions(claim_only_cid)
    n4j_dep = n4j_svc.get_dependent_assertions(claim_only_cid)
    assert lb_dep == n4j_dep
    assert lb_dep["count"] >= 1
    assert all(set(r.keys()) == {"assertion_id", "verdict", "status", "role"} for r in lb_dep["assertions"])

    assert lb_svc.get_dependent_assertions("C9999999") == n4j_svc.get_dependent_assertions("C9999999")
    assert lb_svc.get_dependent_assertions("C9999999")["count"] == 0


def test_search_claims_rrf_delegates_to_group_claims(oracle_fixture, monkeypatch):
    service, _tmp, _res = oracle_fixture

    called: dict[str, object] = {}

    class _FakeCorpus:
        def __init__(self, records):
            self.records = records

        def paper(self, cid):
            return self.records[cid]["source_pmid"]

    class _FakeGC:
        @staticmethod
        def tokens(text):
            return [w for w in text.lower().split() if len(w) > 2]

        @staticmethod
        def load(rev, root=None):
            called["rev"] = rev
            called["root"] = root
            return "abc1234", {
                "C0013": {"claim_id": "C0013", "source_pmid": "PMID:32187457", "claim_text": "Selumetinib reduced tumor pain."},
                "C5761": {"claim_id": "C5761", "source_pmid": "PMID:32187457", "claim_text": "Selumetinib reduced pain interference."},
            }

        Corpus = _FakeCorpus

        @staticmethod
        def search(corpus, query, commit, explicit_entities=(), root=None):
            called["query"] = query
            called["commit"] = commit
            called["explicit_entities"] = explicit_entities
            return (
                [("C0013", "search ent#1 lex#1"), ("C5761", "search ent#2 lex#2")],
                {
                    "grounded_entities": ["CHEBI:90227"],
                    "grounding_gaps": [{"claim_id": "C5761", "paper": "PMID:32187457", "missing_entity": "CHEBI:90227"}],
                },
            )

    monkeypatch.setattr(MO, "_load_group_claims", lambda: _FakeGC)

    res = service.search_claims_rrf(
        query="selumetinib pain",
        entities=["CHEBI:90227"],
        rev="HEAD",
        limit=1,
    )
    assert called["query"] == "selumetinib pain"
    assert called["explicit_entities"] == ("CHEBI:90227",)
    assert called["rev"] == "HEAD"
    assert res["revision"] == "abc1234"
    assert res["total"] == 2
    assert res["count"] == 1
    assert res["claims"][0]["claim_id"] == "C0013"
    assert res["claims"][0]["paper"] == "PMID:32187457"
    assert res["grounded_entities"] == ["CHEBI:90227"]
    assert len(res["grounding_gaps"]) == 1

    # Empty / stopword query returns clean empty payload without calling search()
    empty = service.search_claims_rrf(query="a", limit=5)
    assert empty["count"] == 0
    assert empty["claims"] == []


def test_build_graph_apply_plan_hooks_assertion_plan_neo4j():
    """Verify scripts/build_graph.py:apply_plan() invokes apply_assertion_plan_neo4j() when assertions exist."""
    bg_spec = importlib.util.spec_from_file_location("build_graph_for_mcp", ROOT / "scripts" / "build_graph.py")
    BG = importlib.util.module_from_spec(bg_spec)
    bg_spec.loader.exec_module(BG)

    ag = MO._load_assertion_graph()
    a_plan = ag.make_assertion_plan(ag.load_accepted_assertions(ROOT / "assertions" / "accepted"))
    assert len(a_plan["nodes"]) >= 5

    queries: list[str] = []

    class _FakeRes:
        def consume(self):
            return None

        def data(self):
            return []

    class _FakeTx:
        def run(self, query, **kwargs):
            queries.append(query)
            return _FakeRes()

    minimal_plan = {
        "seed_files": [],
        "counters": {},
        "entities": {},
        "names": {},
        "publications": {},
        "claims": [],
        "edges": [],
        "edge_types": {},
        "assertion_plan": a_plan,
    }
    rep = BG.apply_plan(_FakeTx(), minimal_plan)
    assert rep["assertions"]["assertions"] == len(a_plan["nodes"])
    assert any("MERGE (a:Assertion {id: row.id})" in q for q in queries)
    assert any("MATCH (a:Assertion {id: row.assertion_id}), (c:Claim {claim_id: row.claim_id})" in q for q in queries)
