"""Load and validate per-stage model tiers for claim_pipeline.py."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

VALID_MODEL_TIERS = frozenset({"inherit", "pro", "flash", "flash_lite"})
STAGES = ("dirk", "otto", "archie", "rey")
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "stage_models.yaml"


def load_stage_models(
    config_path: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Load per-stage model tiers from YAML and apply optional Arg overrides.

    Args:
        config_path: Path to a YAML file with a top-level `stages:` mapping
            (or flat `dirk`/`otto`/`archie`/`rey` keys). Defaults to
            `scripts/workflows/stage_models.yaml`.
        overrides: Optional mapping of per-stage overrides using either
            `<stage>_model` (e.g. `otto_model`) or `<stage>` keys. Empty/None
            values are ignored so the YAML value stands.

    Returns:
        Dict mapping each stage (`dirk`, `otto`, `archie`, `rey`) to a valid
        model tier string.
    """
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Stage model config not found: {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"Expected mapping in {path}, got {type(raw).__name__}")

    stage_cfg = raw.get("stages", raw)
    if not isinstance(stage_cfg, dict):
        raise ValueError(f"Expected mapping under 'stages' in {path}, got {type(stage_cfg).__name__}")

    unknown_stages = set(stage_cfg) - set(STAGES)
    if unknown_stages:
        raise ValueError(f"Unknown stage(s) in {path}: {sorted(unknown_stages)}")

    overrides = overrides or {}
    resolved: dict[str, str] = {}
    for stage in STAGES:
        override_val = overrides.get(f"{stage}_model")
        if override_val is None or str(override_val).strip() == "":
            override_val = overrides.get(stage)
        raw_val = override_val if (override_val is not None and str(override_val).strip() != "") else stage_cfg.get(stage, "inherit")
        val = str(raw_val).strip()
        if val not in VALID_MODEL_TIERS:
            raise ValueError(
                f"Invalid model tier for stage {stage!r}: {val!r}; "
                f"expected one of {sorted(VALID_MODEL_TIERS)}"
            )
        resolved[stage] = val
    return resolved
