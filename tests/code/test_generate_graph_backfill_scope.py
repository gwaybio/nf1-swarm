"""A targeted (--only) migration from scripts/generate_graph_backfill.py must not touch unlisted claims.

Review finding on PR 183: the statement that stamps graph_representation 'direct_edge' was global, so a migration
generated for two claims could also change any other accepted claim that lacked the property. These tests run the
generator on the real accepted claims into a temp file and read the generated Cypher (no database).
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gen_backfill", ROOT / "scripts" / "generate_graph_backfill.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)
STAMP = "WHERE c.graph_representation IS NULL"


def _run(tmp_path, only):
    out = tmp_path / "099_scope_test.cypher"
    gen.main(str(out), str(ROOT / "claims" / "accepted"), only, False, "scope test" if only else "")
    return out.read_text()


def test_targeted_run_stamps_only_the_listed_claims(tmp_path):
    text = _run(tmp_path, {"C0009", "C0010"})
    stamp = [s for s in text.split(";") if STAMP in s]
    assert len(stamp) == 1 and "c.claim_id IN ['C0009', 'C0010']" in stamp[0]


def test_full_run_still_stamps_every_accepted_claim(tmp_path):
    text = _run(tmp_path, set())
    stamp = [s for s in text.split(";") if STAMP in s]
    assert len(stamp) == 1 and "claim_id IN" not in stamp[0]
