"""Tests for scripts/workflows/model_config.py and stage_models.yaml."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "model_config", ROOT / "scripts" / "workflows" / "model_config.py"
)
model_config = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(model_config)


def test_default_stage_models_yaml_valid():
    models = model_config.load_stage_models()
    assert set(models) == {"dirk", "otto", "archie", "rey"}
    assert all(v in model_config.VALID_MODEL_TIERS for v in models.values())


def test_overrides_take_precedence_and_blanks_ignored(tmp_path: Path):
    cfg = tmp_path / "models.yaml"
    cfg.write_text("stages:\n  dirk: flash\n  otto: flash_lite\n  archie: pro\n  rey: inherit\n")
    models = model_config.load_stage_models(
        cfg, overrides={"dirk_model": "", "otto_model": "flash", "rey_model": "pro"}
    )
    assert models == {"dirk": "flash", "otto": "flash", "archie": "pro", "rey": "pro"}


def test_invalid_tier_raises(tmp_path: Path):
    cfg = tmp_path / "bad.yaml"
    cfg.write_text("stages:\n  dirk: turbo_max\n")
    with pytest.raises(ValueError, match="Invalid model tier"):
        model_config.load_stage_models(cfg)


def test_unknown_stage_raises(tmp_path: Path):
    cfg = tmp_path / "bad_stage.yaml"
    cfg.write_text("stages:\n  kim: flash\n")
    with pytest.raises(ValueError, match="Unknown stage"):
        model_config.load_stage_models(cfg)
