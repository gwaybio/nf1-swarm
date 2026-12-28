"""Unit and integration tests for scripts/build_ladybug.py (Option A embedded graph backend, issue #893).

Run:
  uv run --extra dev --extra ladybug pytest tests/test_build_ladybug.py -q
"""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

lb = pytest.importorskip("ladybug")

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_ladybug", ROOT / "scripts" / "build_ladybug.py")
LB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(LB)

ACCEPTED = sorted((ROOT / "claims" / "accepted").glob("*.json"))


def _pick_fixture_claims() -> list[str]:
    """Select a small, diverse subset of real accepted claims (triples + claim-only)."""
    picked: list[str] = []
    seen_preds: set[str] = set()
    claim_only_count = 0

    for f in ACCEPTED:
        j = json.loads(f.read_text())
        t = j.get("semantic_triple")
        if t:
            pred = t["predicate"]
            if pred not in seen_preds and len(seen_preds) < 5:
                seen_preds.add(pred)
                picked.append(f.stem)
        elif claim_only_count < 3:
            claim_only_count += 1
            picked.append(f.stem)
        if len(seen_preds) >= 5 and claim_only_count >= 3:
            break
    assert len(picked) >= 5
    return picked


@pytest.fixture()
def mini_root(tmp_path: Path) -> Path:
    """Create a tiny repo root with seeds + 8 real accepted claims for fast tests."""
    for sub in ("accepted", "rejected", "pending"):
        (tmp_path / "claims" / sub).mkdir(parents=True)
    for cid in _pick_fixture_claims():
        shutil.copy(ROOT / "claims" / "accepted" / f"{cid}.json", tmp_path / "claims" / "accepted" / f"{cid}.json")
    shutil.copytree(ROOT / "knowledge-graph" / "seeds", tmp_path / "knowledge-graph" / "seeds")
    return tmp_path


def test_build_passes_all_14_checks_and_swaps_atomically(mini_root: Path, tmp_path: Path):
    out = tmp_path / "out" / "nf1_test.lbug"
    res = LB.build_database(out, root=mini_root, validate=False, fts=False)

    assert res["ok"] is True
    assert len(res["checks"]) == 14
    assert all(ok for _, ok, _ in res["checks"]), [c for c in res["checks"] if not c[1]]
    assert out.exists() and out.stat().st_size > 0
    # Temp build directory and WAL should not be left behind
    assert not list(out.parent.glob(".nf1_lbug_build_*"))
    assert not (out.parent / (out.name + ".wal")).exists()


def test_check_matches_fresh_build_and_detects_drift(mini_root: Path, tmp_path: Path):
    out = tmp_path / "nf1_check.lbug"
    assert LB.main(["--root", str(mini_root), "--output", str(out), "--no-validate"]) == 0
    assert LB.main(["--root", str(mini_root), "--output", str(out), "--check", "--no-validate"]) == 0

    # Mutate one claim file after the build -> --check must detect drift and exit 1
    first_claim = sorted((mini_root / "claims" / "accepted").glob("*.json"))[0]
    j = json.loads(first_claim.read_text())
    j["claim_text"] = j["claim_text"] + " [drift-sentinel]"
    first_claim.write_text(json.dumps(j))

    chk = LB.check_database(out, root=mini_root, validate=False)
    assert chk["ok"] is False
    assert chk["same"] is False
    assert chk["diff"]["nodes"]["only_in_existing"] >= 1
    assert LB.main(["--root", str(mini_root), "--output", str(out), "--check", "--no-validate"]) == 1


def test_check_missing_file_returns_nonzero(mini_root: Path, tmp_path: Path):
    missing = tmp_path / "does_not_exist.lbug"
    assert LB.main(["--root", str(mini_root), "--output", str(missing), "--check", "--no-validate"]) == 1


def test_fts_index_queries_and_passes_check(mini_root: Path, tmp_path: Path):
    out = tmp_path / "nf1_fts.lbug"
    res = LB.build_database(out, root=mini_root, validate=False, fts=True)
    assert res["ok"] is True

    # --check must still pass even though internal FTS tables exist in the DB
    chk = LB.check_database(out, root=mini_root, validate=False)
    assert chk["ok"] is True
    assert chk["same"] is True

    # Query FTS index using a word from the first fixture claim
    first_text = json.loads(sorted((mini_root / "claims" / "accepted").glob("*.json"))[0].read_text())["claim_text"]
    token = next(w.strip(".,;:()") for w in first_text.split() if len(w.strip(".,;:()")) >= 5 and w.strip(".,;:()").isalpha())

    db = lb.Database(str(out), read_only=True)
    conn = lb.Connection(db)
    try:
        conn.execute("LOAD fts")
        rows = conn.execute(
            "CALL QUERY_FTS_INDEX('Claim', 'claim_text_idx', $q) RETURN node.claim_id, score ORDER BY score DESC LIMIT 5",
            {"q": token},
        ).get_all()
        assert len(rows) >= 1
    finally:
        conn.close()
        db.close()


def test_option_a_cypher_query_parity(mini_root: Path, tmp_path: Path):
    out = tmp_path / "nf1_queries.lbug"
    res = LB.build_database(out, root=mini_root, validate=False, fts=False)
    assert res["ok"] is True

    db = lb.Database(str(out), read_only=True)
    conn = lb.Connection(db)
    try:
        # 1. Entity lookup by CURIE (seed NF1 gene)
        rows = conn.execute("MATCH (g:Gene {id: 'NCBIGene:4763'}) RETURN g.symbol, g.chromosome").get_all()
        assert rows == [["NF1", "17q11.2"]]

        # 2. Multi-hop pathway_traversal.cypher (NF1 -> Neurofibromin -> HRAS -> MAP2K1 -> MAPK1)
        paths = conn.execute(
            "MATCH path = (nf1:Gene {symbol: 'NF1'})-[:ENCODES]->(p:Protein)-[:INHIBITS|ACTIVATES*1..3]->(downstream) "
            "RETURN path LIMIT 25"
        ).get_all()
        assert len(paths) >= 3

        # 3. claims_by_evidence.cypher
        claims = conn.execute(
            "MATCH (c:Claim {status: 'accepted'}) "
            "RETURN c.claim_id, c.claim_text, c.evidence_strength, c.claim_type "
            "ORDER BY c.evidence_strength DESC"
        ).get_all()
        assert len(claims) == len(res["plan"]["claims"])

        # 4. treatment_evidence.cypher (seed Selumetinib & Mirdametinib TREATS Plexiform neurofibroma)
        treatments = conn.execute(
            "MATCH (d:Drug)-[:TREATS]->(target) RETURN d.name, target.id ORDER BY d.name"
        ).get_all()
        assert len(treatments) >= 2
        assert any(r[0] == "Selumetinib" for r in treatments)

        # 5. Claim provenance (HAS_SUBJECT|HAS_OBJECT + EXTRACTED_FROM)
        prov = conn.execute(
            "MATCH (c:Claim)-[:HAS_SUBJECT|HAS_OBJECT]->(e), (c)-[:EXTRACTED_FROM]->(p:Publication) "
            "RETURN c.claim_id, label(e), coalesce(e.name, e.symbol, e.id), p.pmid"
        ).get_all()
        assert len(prov) == sum(len(c["links"]) for c in res["plan"]["claims"])

        # 6. as_of year filtering
        as_of_all = conn.execute(
            "MATCH (c:Claim)-[:EXTRACTED_FROM]->(p:Publication) "
            "WHERE coalesce(c.source_year, p.year) <= 2030 RETURN count(c)"
        ).get_next()[0]
        assert as_of_all == len(res["plan"]["claims"])
    finally:
        conn.close()
        db.close()


def test_build_handles_embedded_newlines_in_claim_and_publication_fields(mini_root: Path, tmp_path: Path):
    """Regression test: LadybugDB's parallel CSV reader rejects quoted newlines unless PARALLEL=false."""
    claim_files = sorted((mini_root / "claims" / "accepted").glob("*.json"))
    first_claim = claim_files[0]
    j = json.loads(first_claim.read_text())
    target_pmid = j["source_pmid"]
    multiline_note = "Line one of notes.\n[Otto 2026-12-17] Line two with, commas and \"quotes\"."
    multiline_title = f"{j['source_title']}\n(Erratum note)"
    j["notes"] = multiline_note
    j["source_title"] = multiline_title
    first_claim.write_text(json.dumps(j))
    # Keep source_title consistent across any other fixture claims sharing the same PMID
    for cf in claim_files[1:]:
        other = json.loads(cf.read_text())
        if other.get("source_pmid") == target_pmid:
            other["source_title"] = multiline_title
            cf.write_text(json.dumps(other))

    out = tmp_path / "nf1_newlines.lbug"
    res = LB.build_database(out, root=mini_root, validate=False, fts=False)
    assert res["ok"] is True

    db = lb.Database(str(out), read_only=True)
    conn = lb.Connection(db)
    try:
        rows = conn.execute(
            "MATCH (c:Claim {claim_id: $cid})-[:EXTRACTED_FROM]->(p:Publication) "
            "RETURN c.notes, p.title",
            {"cid": j["claim_id"]},
        ).get_all()
        assert rows == [[multiline_note, multiline_title]]
    finally:
        conn.close()
        db.close()


def test_build_and_check_with_accepted_assertions_and_drift(mini_root: Path, tmp_path: Path):
    """All 14 checks and --check pass with accepted Assertions loaded, and --check detects assertion drift."""
    claim_files = sorted((mini_root / "claims" / "accepted").glob("*.json"))
    c0 = json.loads(claim_files[0].read_text())["claim_id"]
    c1 = json.loads(claim_files[1].read_text())["claim_id"]

    assertions_dir = mini_root / "assertions" / "accepted"
    assertions_dir.mkdir(parents=True)
    a1_path = assertions_dir / "A0001.json"
    a1 = {
        "schema_version": "1.0.0",
        "assertion_id": "A0001",
        "status": "accepted",
        "question": "Does selumetinib affect NF1 phenotypes?",
        "statement": "Test assertion linking two real claims.",
        "scope": "Test scope.",
        "verdict": "supported",
        "independent_study_count": 2,
        "argument": [
            {"claim_id": c0, "role": "supports", "contribution": "First claim contribution."},
            {"claim_id": c1, "role": "qualifies", "contribution": "Second claim contribution."},
        ],
        "still_open": "Replication.",
        "derivation": {"trigger": "asked_pi", "corpus_commit": "0000000", "tools_run": [], "claims_read": [c0, c1]},
        "curation_history": [{"event": "accepted", "agent": "Agnes", "date": "2026-12-28"}],
    }
    a1_path.write_text(json.dumps(a1), encoding="utf-8")

    out = tmp_path / "nf1_with_assertions.lbug"
    res = LB.build_database(out, root=mini_root, validate=False, fts=False)
    assert res["ok"] is True
    assert len(res["checks"]) == 14
    assert all(ok for _, ok, _ in res["checks"])
    assert res["rep"]["assertions"] == {"assertions": 1, "cites_claim": 2, "supersedes": 0}
    assert res["counts"]["nodes by label"]["Assertion"] == 1
    assert res["counts"]["relationships by type"]["CITES_CLAIM"] == 2

    chk = LB.check_database(out, root=mini_root, validate=False)
    assert chk["ok"] is True
    assert chk["same"] is True

    # Mutate assertion statement -> --check must detect drift
    a1["statement"] = a1["statement"] + " [drift]"
    a1_path.write_text(json.dumps(a1), encoding="utf-8")
    chk_drift = LB.check_database(out, root=mini_root, validate=False)
    assert chk_drift["ok"] is False
    assert chk_drift["same"] is False
