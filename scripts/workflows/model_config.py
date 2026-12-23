"""Load and validate per-stage model tiers for claim_pipeline.py.

Uses only the Python standard library so it runs inside Antigravity's embedded
`run_workflow` interpreter as well as the repo's `uv` environment.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

VALID_MODEL_TIERS = frozenset({"inherit", "pro", "flash", "flash_lite"})
STAGES = ("dirk", "otto", "archie", "rey")
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "stage_models.yaml"


def _parse_simple_yaml(text: str, path: Path) -> dict[str, str]:
    """Parse a flat or `stages:`-nested YAML key: value mapping using stdlib only."""
    stage_cfg: dict[str, str] = {}
    in_stages_block = False
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        # Strip inline comments outside quotes (simple key: value config)
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if ":" not in stripped:
            raise ValueError(f"Expected 'key: value' mapping in {path}:{lineno}: {raw_line!r}")
        key, val = stripped.split(":", 1)
        key = key.strip().strip("'\"")
        val = val.strip().strip("'\"")
        if key == "stages" and val == "" and indent == 0:
            in_stages_block = True
            continue
        if indent == 0 and in_stages_block:
            in_stages_block = False
        if not val:
            raise ValueError(f"Missing value for {key!r} in {path}:{lineno}")
        stage_cfg[key] = val
    return stage_cfg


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

    stage_cfg = _parse_simple_yaml(path.read_text(encoding="utf-8"), path)

    unknown_stages = set(stage_cfg) - set(STAGES)
    if unknown_stages:
        raise ValueError(f"Unknown stage(s) in {path}: {sorted(unknown_stages)}")

    overrides = overrides or {}
    resolved: dict[str, str] = {}
    for stage in STAGES:
        override_val = overrides.get(f"{stage}_model")
        if override_val is None or str(override_val).strip() == "":
            override_val = overrides.get(stage)
        raw_val = (
            override_val
            if (override_val is not None and str(override_val).strip() != "")
            else stage_cfg.get(stage, "inherit")
        )
        val = str(raw_val).strip()
        if val not in VALID_MODEL_TIERS:
            raise ValueError(
                f"Invalid model tier for stage {stage!r}: {val!r}; "
                f"expected one of {sorted(VALID_MODEL_TIERS)}"
            )
        resolved[stage] = val
    return resolved
