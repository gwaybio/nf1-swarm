"""One geometry for the transparent logo, SVG and on-screen header."""

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent


def logo(scale=4, ink="#F3F8FF", accent="#61EFE2", save=False):
    im = Image.new("RGBA", (430 * scale, 96 * scale))
    d = ImageDraw.Draw(im)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 430 96" width="1290" height="288" role="img" aria-label="NF1 Oracle">'
    ]

    def path(points, col, w):
        d.line(
            [(round(x * scale), round(y * scale)) for x, y in points],
            fill=col,
            width=round(w * scale),
            joint="curve",
        )
        svg.append(
            f'<polyline fill="none" stroke="{col}" stroke-width="{w}" stroke-linejoin="round" stroke-linecap="round" points="'
            + " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
            + '"/>'
        )

    def circle(x, y, r, col):
        d.ellipse(
            ((x - r) * scale, (y - r) * scale, (x + r) * scale, (y + r) * scale),
            fill=col,
        )
        svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{col}"/>')

    for sign in [-1, 1]:
        path(
            [
                (8 + 110 * t, 48 + sign * 34 * math.sin(math.pi * t))
                for t in np.linspace(0, 1, 81)
            ],
            accent,
            5,
        )
    network = [(8, 48), (43, 62), (43, 34), (83, 62), (83, 34), (118, 48)]
    path(network, accent, 3.7)
    for x, y in network:
        circle(x, y, 6, ink)
    for s, at, col, weight in [
        ("NF1", 142, accent, "Heavy"),
        ("Oracle", 257, ink, "Bold"),
    ]:
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/lato/Lato-" + weight + ".ttf", round(55 * scale)
        )
        d.text((at * scale, 67 * scale), s, fill=col, font=font, anchor="ls")
        svg.append(
            f'<text x="{at}" y="67" fill="{col}" font-family="Lato, sans-serif" font-size="55" font-weight="{900 if weight == "Heavy" else 700}">{s}</text>'
        )
    if save:
        (HERE / "NF1-Oracle.svg").write_text("\n".join(svg + ["</svg>"]))
        im.save(HERE / "NF1-Oracle.png")
        im.crop((0, 0, 126 * scale, 96 * scale)).save(HERE / "mark.png")
        tile = Image.new("RGB", (510 * scale, 176 * scale), "#060D20")
        tile.paste(im, (40 * scale, 40 * scale), im)
        tile.resize((1020, 352), Image.Resampling.LANCZOS).save(
            HERE / "logo-preview.png"
        )
    return im


@lru_cache(None)
def badge(color):
    from sky import THEMES
    theme = next(name for name, colors in THEMES.items() if colors[0] == tuple(color))
    with Image.open(HERE / 'assets' / f'sun-{theme}.png') as source:
        eye = source.convert('RGBA').resize((216,135), Image.Resampling.LANCZOS)
    header = Image.new('RGBA',(410,135))
    header.alpha_composite(eye)
    font = ImageFont.truetype('/usr/share/fonts/truetype/lato/Lato-Bold.ttf',57)
    ImageDraw.Draw(header).text((223,65),'Oracle',font=font,fill='#F3F8FF',anchor='lm')
    x = np.float32(header)
    return x[:, :, :3], x[:, :, 3:] / 255


def stamp(im, color, compact=False):
    x, a = badge(color)
    if compact:
        import cv2
        x = cv2.resize(x, (344, 113), interpolation=cv2.INTER_AREA)
        a = cv2.resize(a, (344, 113), interpolation=cv2.INTER_AREA)[:, :, None]
        roi = im[45:158, 333:677]
    else:
        roi = im[79:214, 300:710]
    roi[:] = roi * (1 - a) + a * x


if __name__ == "__main__":
    logo(save=True)
