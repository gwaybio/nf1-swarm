#!/usr/bin/env python3
"""On-demand GPT-6.3 Astra custom graphic generator for NF1 Shorts.

Requests a purely declarative JSON vector-primitive spec (zero eval/exec) from
Astra via `script_agent.ask()`, validates every shape deterministically, and
renders a high-contrast preview PNG on the NF1 Shorts dark theme palette.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

THEMES: dict[str, dict[str, str]] = {
    "iris": {"bg": "#0b1020", "accent": "#7dd3fc", "secondary": "#a78bfa", "muted": "#94a3b8", "ink": "#f8fafc"},
    "solar": {"bg": "#140e09", "accent": "#fbbf24", "secondary": "#fb7185", "muted": "#a8a29e", "ink": "#fafaf9"},
    "dawn": {"bg": "#120d1d", "accent": "#f472b6", "secondary": "#60a5fa", "muted": "#94a3b8", "ink": "#f8fafc"},
    "aurora": {"bg": "#071816", "accent": "#34d399", "secondary": "#38bdf8", "muted": "#94a3b8", "ink": "#f8fafc"},
}

ALLOWED_SHAPES = {"circle", "ellipse", "line", "polygon", "rounded_rect", "arc"}
ALLOWED_COLOR_ROLES = {"accent", "secondary", "muted", "ink", "bg"}

GRAPHIC_PROMPT = """You design clean, minimalist, high-contrast scientific icons for vertical 1080x1920 NF1 biology Shorts on a dark background.
Return ONLY a single JSON object with keys:
- "name": short snake_case identifier (e.g. "placebo_bar_compare")
- "theme": one of "iris", "solar", "dawn", "aurora"
- "description": one plain sentence describing the visual metaphor
- "shapes": non-empty list (max 40 items) of declarative vector primitives in normalized [0.0, 1.0] coordinates (keep main graphic inside [0.1, 0.9]):
  - {"type": "circle", "cx": 0.5, "cy": 0.5, "r": 0.2, "stroke": "accent", "fill": null, "width": 4}
  - {"type": "ellipse", "x0": 0.2, "y0": 0.3, "x1": 0.8, "y1": 0.7, "stroke": "accent", "fill": null, "width": 4}
  - {"type": "line", "x0": 0.2, "y0": 0.5, "x1": 0.8, "y1": 0.5, "stroke": "ink", "width": 4}
  - {"type": "polygon", "points": [[0.2, 0.8], [0.5, 0.2], [0.8, 0.8]], "stroke": "accent", "fill": "secondary", "width": 3}
  - {"type": "rounded_rect", "x0": 0.2, "y0": 0.3, "x1": 0.45, "y1": 0.8, "radius": 0.04, "stroke": "accent", "fill": "accent", "width": 3}
  - {"type": "arc", "x0": 0.2, "y0": 0.2, "x1": 0.8, "y1": 0.8, "start": 0, "end": 180, "stroke": "secondary", "width": 4}
Color roles for "stroke" and "fill" MUST be null or one of: "accent", "secondary", "muted", "ink", "bg".
No text inside shapes; keep shapes crisp, legible at small sizes, and scientifically faithful to the brief."""


def _is_unit_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and 0.0 <= float(val) <= 1.0


def validate_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Deterministically validate a declarative graphic JSON spec."""
    if not isinstance(spec, dict):
        raise ValueError("Graphic spec must be a JSON object")
    name = spec.get("name")
    theme = spec.get("theme")
    desc = spec.get("description")
    shapes = spec.get("shapes")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Graphic spec requires non-empty string 'name'")
    if theme not in THEMES:
        raise ValueError(f"Invalid theme {theme!r}; expected one of {sorted(THEMES)}")
    if not isinstance(desc, str) or not desc.strip():
        raise ValueError("Graphic spec requires non-empty string 'description'")
    if not isinstance(shapes, list) or not (1 <= len(shapes) <= 40):
        raise ValueError("Graphic spec requires 1..40 shapes")

    for idx, sh in enumerate(shapes):
        if not isinstance(sh, dict):
            raise ValueError(f"Shape {idx} must be an object")
        stype = sh.get("type")
        if stype not in ALLOWED_SHAPES:
            raise ValueError(f"Shape {idx} has unsupported type {stype!r}")
        for role_key in ("stroke", "fill"):
            role = sh.get(role_key)
            if role is not None and role not in ALLOWED_COLOR_ROLES:
                raise ValueError(f"Shape {idx} has invalid {role_key} color role {role!r}")
        width = sh.get("width", 3)
        min_w = 0 if sh.get("stroke") is None else 1
        if not isinstance(width, (int, float)) or isinstance(width, bool) or not (min_w <= width <= 24):
            raise ValueError(f"Shape {idx} width must be in {min_w}..24")

        if stype == "circle":
            if not all(_is_unit_num(sh.get(k)) for k in ("cx", "cy", "r")):
                raise ValueError(f"Shape {idx} (circle) requires cx, cy, r in [0, 1]")
        elif stype in ("ellipse", "line", "rounded_rect", "arc"):
            if not all(_is_unit_num(sh.get(k)) for k in ("x0", "y0", "x1", "y1")):
                raise ValueError(f"Shape {idx} ({stype}) requires x0, y0, x1, y1 in [0, 1]")
        elif stype == "polygon":
            pts = sh.get("points")
            if not isinstance(pts, list) or len(pts) < 3:
                raise ValueError(f"Shape {idx} (polygon) requires >= 3 [x, y] points")
            for pt in pts:
                if not isinstance(pt, list) or len(pt) != 2 or not all(_is_unit_num(v) for v in pt):
                    raise ValueError(f"Shape {idx} (polygon) has invalid point {pt!r}")
    return spec


def render_spec(spec: dict[str, Any], out_png: Path, size: int = 512) -> Path:
    """Render a validated declarative graphic spec to a PNG using Pillow."""
    validate_spec(spec)
    from PIL import Image, ImageDraw

    palette = THEMES[spec["theme"]]
    img = Image.new("RGBA", (size, size), palette["bg"])
    draw = ImageDraw.Draw(img)

    def px(val: float) -> float:
        return float(val) * size

    def col(role: str | None) -> str | None:
        return palette[role] if role is not None else None

    for sh in spec["shapes"]:
        stype = sh["type"]
        stroke = col(sh.get("stroke"))
        fill = col(sh.get("fill"))
        width = max(1, int(round(float(sh.get("width", 3)) * (size / 512.0))))

        if stype == "circle":
            cx, cy, r = px(sh["cx"]), px(sh["cy"]), px(sh["r"])
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=stroke, width=width)
        elif stype == "ellipse":
            draw.ellipse([px(sh["x0"]), px(sh["y0"]), px(sh["x1"]), px(sh["y1"])], fill=fill, outline=stroke, width=width)
        elif stype == "line":
            draw.line([px(sh["x0"]), px(sh["y0"]), px(sh["x1"]), px(sh["y1"])], fill=stroke or fill, width=width)
        elif stype == "polygon":
            pts = [(px(x), px(y)) for x, y in sh["points"]]
            draw.polygon(pts, fill=fill, outline=stroke)
        elif stype == "rounded_rect":
            rad = px(sh.get("radius", 0.04))
            draw.rounded_rectangle(
                [px(sh["x0"]), px(sh["y0"]), px(sh["x1"]), px(sh["y1"])],
                radius=rad,
                fill=fill,
                outline=stroke,
                width=width,
            )
        elif stype == "arc":
            draw.arc(
                [px(sh["x0"]), px(sh["y0"]), px(sh["x1"]), px(sh["y1"])],
                start=float(sh.get("start", 0)),
                end=float(sh.get("end", 180)),
                fill=stroke or fill,
                width=width,
            )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


def request_graphic(brief: str, theme: str = "iris") -> dict[str, Any]:
    """Ask GPT-6.3 Astra (via script_agent.ask) for a declarative graphic spec."""
    if theme not in THEMES:
        raise ValueError(f"Invalid theme {theme!r}")
    import script_agent

    spec = script_agent.ask(
        GRAPHIC_PROMPT,
        {"brief": brief, "preferred_theme": theme, "palette": THEMES[theme]},
        stage="graphic",
    )
    return validate_spec(spec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brief", help="Plain-English description of the requested icon/diagram")
    parser.add_argument("--theme", choices=sorted(THEMES), default="iris")
    parser.add_argument("--spec-in", type=Path, help="Render an existing local graphic JSON spec (offline)")
    parser.add_argument("--out-png", type=Path, required=True, help="Output preview PNG path")
    parser.add_argument("--out-json", type=Path, help="Optional path to save the validated JSON spec")
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--dry-run", action="store_true", help="Print request payload without calling Astra")
    args = parser.parse_args(argv)

    if args.spec_in:
        spec = validate_spec(json.loads(args.spec_in.read_text()))
        render_spec(spec, args.out_png, size=args.size)
        print(f"Rendered {spec['name']} -> {args.out_png}")
        return 0

    if not args.brief:
        parser.error("Provide --brief or --spec-in")

    if args.dry_run:
        print(json.dumps({"theme": args.theme, "brief": args.brief, "palette": THEMES[args.theme]}, indent=2))
        return 0

    spec = request_graphic(args.brief, theme=args.theme)
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(spec, indent=2) + "\n")
    render_spec(spec, args.out_png, size=args.size)
    print(f"Generated & rendered {spec['name']} -> {args.out_png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
