"""scripts/generate_graph_backfill.py in --reconcile mode (migration 013). No database: the tests read the generated Cypher.

They guard four things the migration depends on:
  * claim text keeps its semicolons (written as the Cypher escape, because bootstrap.py splits statements on every semicolon),
  * a removed claim is deleted only when its claim file is really gone from claims/accepted, and only the edges it emptied are deleted,
  * no statement writes the retired graph_representation property, and one statement removes it,
  * the claim-only path is chosen by a null semantic_triple, not by a field.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gen_backfill", ROOT / "scripts" / "generate_graph_backfill.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)


def _reconcile(tmp_path, remove=("C0025",)):
    out = tmp_path / "099_reconcile_test.cypher"
    gen.main(str(out), str(ROOT / "claims" / "accepted"), set(), False, "", (), True, tuple(remove))
    return out.read_text()


def test_semicolon_in_a_value_is_encoded_not_replaced():
    assert gen.q("a; b") == "'a\\u003B b'"
    assert ";" not in gen.q("a; b; c")


def test_reconcile_text_has_no_literal_semicolon_inside_a_statement(tmp_path):
    text = _reconcile(tmp_path)
    body = [s for s in text.split(";\n") if s.strip()]          # statements end with a semicolon and a newline
    assert all(";" not in s.replace("\\u003B", "") for s in body[:-1])


def test_removal_refuses_a_claim_that_is_still_accepted(tmp_path):
    try:
        _reconcile(tmp_path, remove=("C0001",))
    except SystemExit as e:
        assert "C0001" in str(e)
    else:
        raise AssertionError("removing an accepted claim must be refused")


def test_removal_deletes_only_emptied_non_seed_edges_then_the_node(tmp_path):
    text = _reconcile(tmp_path)
    assert "WHERE old.n_claims = 0 AND old.source IS NULL AND old.approval_date IS NULL\nDELETE old" in text
    assert "MATCH (c:Claim {claim_id: 'C0025'})\nDETACH DELETE c" in text


def test_reconcile_never_writes_graph_representation_and_removes_it(tmp_path):
    text = _reconcile(tmp_path)
    assert "SET c.graph_representation" not in text and ", c.graph_representation" not in text
    assert "REMOVE c.graph_representation" in text


def test_claim_only_follows_a_null_triple(tmp_path):
    text = _reconcile(tmp_path)
    # C0036 has semantic_triple null in claims/accepted: it gets HAS_OBJECT links and nothing subject-side
    assert "MATCH (c:Claim {claim_id: 'C0036', status: 'accepted'})-[h:HAS_SUBJECT]->()\nDELETE h" in text
