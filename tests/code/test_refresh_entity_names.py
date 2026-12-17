"""Offline unit tests for scripts/refresh_entity_names.py."""
from __future__ import annotations

import csv
import importlib.util
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("refresh_entity_names", ROOT / "scripts" / "refresh_entity_names.py")
RN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RN)


def _mock_resp(status_code: int, payload: dict | None = None):
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = payload or {}
    if status_code >= 400:
        r.raise_for_status.side_effect = RuntimeError(f"HTTP {status_code}")
    return r


def test_resolve_via_sri_extracts_labels_and_handles_batch_error():
    sess = MagicMock()
    sess.post.side_effect = [
        _mock_resp(
            200,
            {
                "NCBIGene:7157": {"id": {"identifier": "NCBIGene:7157", "label": "TP53"}},
                "HP:0001250": {"id": {"identifier": "HP:0001250"}, "equivalent_identifiers": [{"label": "Seizure"}]},
                "UMLS:UNKNOWN": None,
            },
        ),
        RuntimeError("transient timeout"),
    ]
    got = RN.resolve_via_sri(
        ["NCBIGene:7157", "HP:0001250", "UMLS:UNKNOWN", "MONDO:0005015"],
        batch_size=3,
        session=sess,
    )
    assert got == {"NCBIGene:7157": "TP53", "HP:0001250": "Seizure"}


def test_fallback_resolvers_cellosaurus_uniprot_ols4():
    sess = MagicMock()
    sess.get.return_value = _mock_resp(
        200,
        {"Cellosaurus": {"cell-line-list": [{"name-list": [{"type": "identifier", "value": "ST88-14"}]}]}},
    )
    assert RN.resolve_via_cellosaurus("CVCL_8916", session=sess) == "ST88-14"

    sess_u = MagicMock()
    sess_u.get.return_value = _mock_resp(
        200,
        {"proteinDescription": {"recommendedName": {"fullName": {"value": "Neurofibromin"}}}},
    )
    assert RN.resolve_via_uniprot("UniProtKB:P21359", session=sess_u) == "Neurofibromin"

    sess_o = MagicMock()
    sess_o.get.return_value = _mock_resp(
        200,
        {"_embedded": {"terms": [{"label": "Lisch nodules"}]}},
    )
    assert RN.resolve_via_ols4("HP:0009737", session=sess_o) == "Lisch nodules"

    # Network error returns None gracefully
    sess_err = MagicMock()
    sess_err.get.side_effect = RuntimeError("offline")
    assert RN.resolve_via_ols4("HP:0009737", session=sess_err) is None
    assert RN.resolve_via_cellosaurus("CVCL_8916", session=sess_err) is None
    assert RN.resolve_via_uniprot("UniProtKB:P21359", session=sess_err) is None


def test_refresh_preserves_existing_rows_sorts_and_supports_dry_run(tmp_path: Path, monkeypatch):
    # Minimal repo fixture with seeds + 3 real accepted claims
    for sub in ("accepted", "rejected", "pending"):
        (tmp_path / "claims" / sub).mkdir(parents=True)
    for f in sorted((ROOT / "claims" / "accepted").glob("*.json"))[:3]:
        shutil.copy(f, tmp_path / "claims" / "accepted" / f.name)
    shutil.copytree(ROOT / "knowledge-graph" / "seeds", tmp_path / "knowledge-graph" / "seeds")

    csv_path = tmp_path / "knowledge-graph" / "seeds" / "entity_names.csv"
    csv_path.write_text("id,label,name\nZZZ:0001,Gene,PreservedCustomName\n", encoding="utf-8")

    def _fake_resolve(missing, *, batch_size=250, workers=8):
        out = {(ident, lbl): f"NameFor_{ident}" for ident, lbl in missing[:2]}
        return out, {"sri": len(out), "cellosaurus": 0, "uniprot": 0, "ols4": 0}

    monkeypatch.setattr(RN, "resolve_missing_names", _fake_resolve)

    # Dry run must not touch CSV
    rep_dry = RN.refresh_entity_names(root=tmp_path, csv_path=csv_path, dry_run=True)
    assert rep_dry["before_count"] == 1
    assert rep_dry["newly_resolved"] == 2
    assert len(list(csv.DictReader(csv_path.open()))) == 1

    # Real run preserves existing row, appends new rows, and sorts by (id, label)
    rep = RN.refresh_entity_names(root=tmp_path, csv_path=csv_path, dry_run=False)
    assert rep["after_count"] == 3
    rows = list(csv.DictReader(csv_path.open()))
    assert len(rows) == 3
    assert any(r["id"] == "ZZZ:0001" and r["name"] == "PreservedCustomName" for r in rows)
    keys = [(r["id"], r["label"]) for r in rows]
    assert keys == sorted(keys)
