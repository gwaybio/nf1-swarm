"""Tests for scripts/batch_ground_lookup.py (offline-safe)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "batch_ground_lookup", ROOT / "scripts" / "batch_ground_lookup.py"
)
bgl = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bgl)


def test_core_cache_hits_without_network(monkeypatch):
    def fail_network(*args, **kwargs):
        raise AssertionError("Network should not be called for cached NF1 entities")

    monkeypatch.setattr(bgl.requests, "post", fail_network)
    monkeypatch.setattr(bgl.requests, "get", fail_network)

    res = bgl.run_batch(
        names=["NF1", "Neurofibromatosis Type 1", "selumetinib", "human"],
        curies=[],
        triples=[],
    )
    assert res["names"]["NF1"]["cache_hit"] is True
    assert res["names"]["NF1"]["best"]["id"] == "NCBIGene:4763"
    assert res["names"]["Neurofibromatosis Type 1"]["best"]["id"] == "MONDO:0018975"
    assert res["names"]["selumetinib"]["best"]["id"] == "CHEBI:90227"
    assert res["names"]["human"]["best"]["id"] == "NCBITaxon:9606"


def test_non_cached_lookup_and_normalization(monkeypatch):
    class FakeResp:
        def __init__(self, payload, ok=True):
            self._payload = payload
            self.ok = ok
            self.status_code = 200 if ok else 500

        def json(self):
            return self._payload

        def raise_for_status(self):
            if not self.ok:
                raise RuntimeError("HTTP error")

    def fake_post(url, **kwargs):
        if "name-resolution" in url:
            return FakeResp([{"curie": "NCBIGene:1234", "label": "FAKE1", "types": ["biolink:Gene"], "taxa": ["NCBITaxon:9606"]}])
        if "nodenormalization" in url:
            return FakeResp({"NCBIGene:1234": {"id": {"identifier": "NCBIGene:1234", "label": "FAKE1"}, "type": ["biolink:Gene"]}})
        raise AssertionError(f"Unexpected POST {url}")

    monkeypatch.setattr(bgl.requests, "post", fake_post)
    res = bgl.run_batch(names=["FAKE1"], curies=[], triples=[])
    assert res["names"]["FAKE1"]["cache_hit"] is False
    assert res["names"]["FAKE1"]["best"]["id"] == "NCBIGene:1234"
    assert res["normalized_curies"]["NCBIGene:1234"]["canonical_id"] == "NCBIGene:1234"


def test_invalid_triple_spec_handled_cleanly():
    out = bgl.check_triple("ONLY_ONE_PART")
    assert "error" in out
