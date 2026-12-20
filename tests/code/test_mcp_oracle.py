"""Unit and integration tests for scripts/mcp_oracle.py (issue #1674).

Run:
  uv run --extra dev --extra ladybug --extra mcp pytest tests/code/test_mcp_oracle.py -q
"""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("mcp_oracle", ROOT / "scripts" / "mcp_oracle.py")
MO = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MO)

_lb_spec = importlib.util.spec_from_file_location("build_ladybug_for_mcp", ROOT / "scripts" / "build_ladybug.py")
BL = importlib.util.module_from_spec(_lb_spec)
_lb_spec.loader.exec_module(BL)

ACCEPTED = sorted((ROOT / "claims" / "accepted").glob("*.json"))


@pytest.fixture(autouse=True)
def _no_pubmed(monkeypatch):
    """Keep every test offline: citations fall back to PMID text unless a test supplies authors."""
    monkeypatch.setattr(MO, "pubmed_author_lookup", lambda pmids, timeout=5.0: {})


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


def test_expand_claim_query_substitutes_equivalent_terms():
    assert MO.expand_claim_query("MPNST selumetinib")[0] == "MPNST selumetinib"
    variants = MO.expand_claim_query("MPNST selumetinib")
    assert "malignant peripheral nerve sheath tumor selumetinib" in variants
    assert "MPNST AZD6244" in variants
    # Case-insensitive, and whole terms only: 'MEK' must not match inside 'MEKK'
    assert "MAP2K1 inhibitor" in MO.expand_claim_query("mek inhibitor")
    assert MO.expand_claim_query("MEKK signalling") == ["MEKK signalling"]
    assert MO.expand_claim_query("") == []
    assert len(MO.expand_claim_query("MPNST JMML GAP pNF OPG selumetinib MEK ERK")) <= MO._MAX_QUERY_VARIANTS


@pytest.mark.parametrize(
    "authors, expected",
    [
        (["Messiaen L"], "Messiaen, 2009"),
        (["Messiaen L", "Legius E"], "Messiaen & Legius, 2009"),
        (["Messiaen L", "Legius E", "Way GP"], "Messiaen et al., 2009"),
        (["van der Berg AB", "Smith J", "Doe J"], "van der Berg et al., 2009"),
        (["NF1 Consortium"], "NF1 Consortium, 2009"),
    ],
)
def test_format_citation_author_year(authors, expected):
    c = MO.format_citation(authors, 2009, "DOI:10.1001/jama.2009.1663", "PMID:19920235")
    assert c["text"] == expected
    assert c["authors_known"] is True
    assert c["doi"] == "10.1001/jama.2009.1663"
    assert c["doi_url"] == "https://doi.org/10.1001/jama.2009.1663"
    assert c["pubmed_url"] == "https://pubmed.ncbi.nlm.nih.gov/19920235/"


def test_format_citation_without_authors_or_doi_falls_back_to_pmid():
    c = MO.format_citation([], "2009-11-18", None, "19920235")
    assert c["text"] == "PMID:19920235, 2009"
    assert c["authors_known"] is False
    assert c["doi_url"] is None
    assert MO.format_citation(None, 2009, "https://doi.org/10.1/x", None)["doi"] == "10.1/x"


def test_collapse_gene_orthologs_keeps_human_and_lists_others():
    matches = [
        {"curie": "NCBIGene:18015", "label": "Gene", "name": "Nf1", "taxon": None},
        {"curie": "NCBIGene:4763", "label": "Gene", "name": "NF1", "taxon": MO.HUMAN_TAXON},
        {"curie": "NCBIGene:326708", "label": "Gene", "name": "nf1a", "taxon": None},
        {"curie": "MONDO:0018975", "label": "Disease", "name": "Neurofibromatosis type 1", "taxon": None},
    ]
    out = MO._collapse_gene_orthologs(matches)
    assert [m["curie"] for m in out] == ["NCBIGene:4763", "NCBIGene:326708", "MONDO:0018975"]
    assert out[0]["other_species_curies"] == ["NCBIGene:18015"]
    # No human member: nothing to prefer, so both stay
    mouse_only = [
        {"curie": "NCBIGene:1", "label": "Gene", "name": "Abc", "taxon": None},
        {"curie": "NCBIGene:2", "label": "Gene", "name": "abc", "taxon": None},
    ]
    assert len(MO._collapse_gene_orthologs(mouse_only)) == 2


def test_rank_linked_claims_prefers_subject_then_specific_then_strength():
    rows = [
        {"claim_id": "C1", "link_type": "HAS_OBJECT", "n_linked_entities": 1, "evidence_strength": 5},
        {"claim_id": "C2", "link_type": "HAS_SUBJECT", "n_linked_entities": 9, "evidence_strength": 5},
        {"claim_id": "C3", "link_type": "HAS_SUBJECT", "n_linked_entities": 2, "evidence_strength": 2},
        {"claim_id": "C4", "link_type": "HAS_SUBJECT", "n_linked_entities": 2, "evidence_strength": 4},
    ]
    assert [r["claim_id"] for r in MO.rank_linked_claims(rows)] == ["C4", "C3", "C2", "C1"]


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


def test_get_claim_returns_full_record_for_verification(oracle_fixture, monkeypatch):
    service, tmp, _res = oracle_fixture
    f = sorted((tmp / "claims" / "accepted").glob("*.json"))[0]
    j = json.loads(f.read_text(encoding="utf-8"))
    pmid_digits = j["source_pmid"].split(":", 1)[1]
    monkeypatch.setattr(MO, "pubmed_author_lookup", lambda pmids, timeout=5.0: {pmid_digits: ["Doe J", "Roe R", "Poe P"]})
    service._author_cache.clear()

    rec = service.get_claim(j["claim_id"])
    assert rec["found"] is True
    assert rec["claim"]["claim_text"] == j["claim_text"]
    assert rec["source_quote"] == j["source_quote"]
    assert rec["publication"]["pmid"] == j["source_pmid"]
    assert rec["citation"]["text"] == f"Doe et al., {j['source_year']}"
    assert rec["citation"]["pubmed_url"] == f"https://pubmed.ncbi.nlm.nih.gov/{pmid_digits}/"
    if j.get("source_doi"):
        assert rec["citation"]["doi_url"] == "https://doi.org/" + j["source_doi"].split(":", 1)[-1]
    assert rec["linked_entities"] and all("link_type" in e and "curie" in e for e in rec["linked_entities"])
    service._author_cache.clear()

    assert service.get_claim("C99999999")["found"] is False
    assert service.get_claim("")["found"] is False


def test_get_entity_neighborhood_ranks_and_pages_linked_claims(oracle_fixture):
    service, _tmp, _res = oracle_fixture
    full = service.get_entity_neighborhood("NCBIGene:4763", limit=100, allow_online_lookup=False)
    total = full["total_linked_claims"]
    assert total >= 2
    ids = [c["claim_id"] for c in full["linked_claims"]]
    assert ids == [c["claim_id"] for c in MO.rank_linked_claims(full["linked_claims"])]
    assert all("citation" in c and "n_linked_entities" in c for c in full["linked_claims"])

    first = service.get_entity_neighborhood("NCBIGene:4763", limit=1, offset=0, allow_online_lookup=False)
    second = service.get_entity_neighborhood("NCBIGene:4763", limit=1, offset=1, allow_online_lookup=False)
    assert first["linked_claims"][0]["claim_id"] == ids[0]
    assert second["linked_claims"][0]["claim_id"] == ids[1]
    assert first["next_offset"] == 1
    last = service.get_entity_neighborhood("NCBIGene:4763", limit=1, offset=total - 1, allow_online_lookup=False)
    assert last["next_offset"] is None


def test_search_claims_reports_when_filters_remove_matches(oracle_fixture):
    service, tmp, _res = oracle_fixture
    first_claim = json.loads(sorted((tmp / "claims" / "accepted").glob("*.json"))[0].read_text(encoding="utf-8"))
    token = next(
        w.strip(".,;:()") for w in first_claim["claim_text"].split()
        if len(w.strip(".,;:()")) >= 5 and w.strip(".,;:()").isalpha()
    )
    res = service.search_claims(token, min_strength=6, allow_online_lookup=False)
    assert res["count"] == 0
    assert res["matches_without_filters"] >= 1
    assert "filters removed" in res["note"]
    assert res["queries_run"][0] == token
    unfiltered = service.search_claims(token, allow_online_lookup=False)
    assert "matches_without_filters" not in unfiltered
    assert unfiltered["claims"][0]["citation"]["text"]


def test_resolve_entity_collapses_gene_orthologs(oracle_fixture):
    service, _tmp, _res = oracle_fixture
    res = service.resolve_entity("NF1", label="Gene", allow_online_lookup=False)
    top = res["matches"][0]
    assert top["curie"] == "NCBIGene:4763"
    assert top["taxon"] == MO.HUMAN_TAXON
    raw = service.resolve_entity("NF1", label="Gene", allow_online_lookup=False, collapse_orthologs=False)
    assert all("other_species_curies" not in m for m in raw["matches"])
    # Whatever was folded into the human match is no longer listed on its own
    assert not set(top.get("other_species_curies", [])) & {m["curie"] for m in res["matches"]}


def test_fastmcp_registers_all_seven_tools(oracle_fixture):
    pytest.importorskip("mcp")
    service, _tmp, _res = oracle_fixture
    mcp = MO.create_mcp_server(service)
    tool_names = set(mcp._tool_manager._tools.keys())
    assert tool_names == {
        "resolve_entity",
        "search_claims",
        "get_entity_neighborhood",
        "get_claim",
        "find_paths",
        "get_schema",
        "run_cypher_readonly",
    }
