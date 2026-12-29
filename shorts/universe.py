"""One world coordinate and one screen position per graph ID, even during a handoff."""

from math import cos, pi, sin

import cv2 as cv
import numpy as np
from sky import THEMES, WHITE, H, W, dot, ln, sm, text

# Layout groups come from identifier families, never inferred biological edges.
group = {
    "NCBIGene": 0,
    "MONDO": 1,
    "HP": 2,
    "UniProtKB": 3,
    "GO": 4,
    "REACT": 4,
    "CHEBI": 5,
    "PUBCHEM.COMPOUND": 5,
    "UNII": 5,
}
labels = ["Genes", "Conditions", "Clinical signs", "Proteins", "Pathways", "Compounds"]
centres = np.array(
    [
        [-135, 5],
        [134, 5],
        [272, 191],
        [-236, -164],
        [123, -244],
        [-258, 244],
        [357, -55],
    ],
    float,
)


def tint(rgb, amount):
    return tuple(np.clip(np.array(rgb) * amount, 0, 255).astype(int).tolist())


class Universe:
    def __init__(self, cfg, graph, cut, beat):
        self.beat = beat
        self.flight = cut.get('smooth_intro',False)
        self.theme = THEMES[cut["theme"]]
        a, b = self.theme[:2]
        self.colors = np.array(
            [
                a,
                b,
                np.array(b) * 0.62 + np.array(WHITE) * 0.38,
                np.array(a) * 0.55 + np.array(WHITE) * 0.45,
                b,
                a,
                WHITE,
            ],
            float,
        )
        self.ids = sorted(graph["degree"])
        self.ix = {s: i for i, s in enumerate(self.ids)}
        self.typ = np.array([group.get(s.split(":")[0], 6) for s in self.ids])
        self.r = np.log1p([graph["degree"][s] for s in self.ids])
        self.edges = np.array(
            [[self.ix[s], self.ix[o]] for s, o, k, n in graph["links"]]
        )
        self.n = np.array([n for s, o, k, n in graph["links"]])
        self.scenes = []
        for shot in cut["scenes"]:
            s, k, o, _ = graph["featured"][shot["link"]]
            assert any((s, k, o) == (x, r, y) for x, y, r, n in graph["links"])
            self.scenes.append((self.ix[s], self.ix[o]))
        rng = np.random.default_rng(6318)
        self.xy = centres[self.typ] + rng.normal(size=(len(self.ids), 2)) * [86, 64]
        self.dep = rng.uniform(-0.24, 0.32, len(self.ids))
        for alias, loc in {
            "gene": (-106, 0),
            "nf": (106, 0),
            "prot": (-205, -112),
            "ras": (74, -205),
            "spot": (243, 126),
            "eye": (312, 226),
            "spine": (169, 251),
            "learning": (300, 71),
            "tumor": (176, 140),
        }.items():
            if alias in cfg["nodes"] and cfg["nodes"][alias][0] in self.ix:
                idx = self.ix[cfg["nodes"][alias][0]]
                self.xy[idx] = loc
                self.dep[idx] = 0
        self.stars = rng.random((2500, 3))
        self.noise = np.zeros((480, 270))
        y, x = np.mgrid[-1:1:480j, -1:1:270j]
        for k in (6, 11, 23, 55, 91):
            self.noise += cv.resize(
                rng.normal(size=(k, k)), (270, 480), interpolation=cv.INTER_CUBIC
            ) / (k**0.36)
        base = np.full((480, 270, 3), [3.0, 6.0, 18.0])
        for side, col in [(-1, self.theme[2]), (1, self.theme[3])]:
            base += (
                np.exp(-((x - side) ** 2 * 2.1 + (y + 0.13 * side) ** 2 * 3.4))[
                    :, :, None
                ]
                * np.clip(0.59 + 0.24 * self.noise, 0.1, 1.1)[:, :, None]
                * col
            )
        self.base = cv.resize(np.uint8(base), (W, H))
        self.nebula = []
        for j in range(7):
            v, u = np.mgrid[-1:1:160j, -1:1:200j]
            gas = np.zeros_like(v)
            for k in (4, 9, 18, 42, 82):
                gas += (
                    cv.resize(
                        rng.random((k, k)), (200, 160), interpolation=cv.INTER_CUBIC
                    )
                    * k**-0.26
                )
            gas = np.clip(gas - 0.5, 0, 2) ** 1.8 * np.exp(-3.1 * (u * u + v * v))
            self.nebula.append(
                np.uint8(np.clip(gas[:, :, None] * self.colors[j] * 0.36, 0, 180))
            )
        mask = (
            np.clip(
                (1.04 - np.exp(-((x + 0.06) ** 2 * 5 + (y + 0.24) ** 2 * 8))) * 0.78,
                0.14,
                0.82,
            )
            * np.clip((0.34 - y) * 6, 0, 1)
            * np.clip((y + 0.7) * 8, 0, 1)
        )
        self.mask = cv.resize(np.uint8(255 * mask), (W, H))
        self.mask = cv.cvtColor(self.mask, cv.COLOR_GRAY2RGB)
        self.show = (self.n >= 4) | (rng.random(len(self.n)) < 0.23)
        self.active = set(v for pair in self.scenes for v in pair)

    def anchors(self, t):
        """Lift an endpoint, hold it in place when the following shot shares it, then return it."""
        i = max(0, int(t // self.beat))
        w = sm((t - 1.15) / 1.94)
        bank = {}
        for h in range(max(0, i - 1), min(len(self.scenes), i + 2)):
            start = h * self.beat
            end = start + self.beat
            weight = min(
                sm((t - start + 0.70) / 1.26) if h else w,
                sm((end - t + 0.52) / 1.18) if h + 1 < len(self.scenes) else 1,
            )
            if weight <= 0 and not (h == 0 and t < 1.15):
                continue
            weight = max(0.00001, weight)
            for j, node in enumerate(self.scenes[h]):
                if node not in bank:
                    bank[node] = []
                bank[node].append((j, weight))
        result = {}
        for node, vals in bank.items():
            weights = sum(v for _, v in vals)
            slot = sum(j * v for j, v in vals) / weights
            amount = min(1, weights)
            if len(vals) == 2:
                amount = max(amount, sm(min(weights, 1)))
            result[node] = (slot, amount)
        return result

    def draw(self, t):
        i = max(0, int(t // self.beat))
        q = max(0, t) % self.beat
        a, b = self.theme[:2]
        near = min(q, self.beat - q)
        turn = (
            1 - sm(near / 1.08) if t > 3 and t < len(self.scenes) * self.beat - 1 else 0
        )
        dive = sm((t - 0.82) / 2.35)
        quiet = sm((t - 1.05) / 1.49)
        theta = 0.073 * sin(0.37 * t) * dive + 0.09 * sin(pi * dive)
        rot = np.array([[cos(theta), sin(theta)], [-sin(theta), cos(theta)]])
        scale = 1.01 + 1.38 * dive + 0.07 * sin(t * 0.68) - 0.35 * turn
        center = np.array(
            [502 + sin(0.64 * t) * 17 * dive, 819 + 105 * dive + sin(0.34 * t) * 17]
        )
        home = center + (self.xy @ rot) * scale * (1 + self.dep[:, None] * dive)
        pt = home.copy()
        lift = self.anchors(t)
        for j, (slot, strength) in lift.items():
            pt[j] = home[j] * (1 - strength) + strength * np.array(
                [247 + 510 * slot, 1100]
            )
        subpixel = self.flight
        fixed = np.rint(pt * 256).astype(np.int32) if subpixel else None
        pt = np.int32(pt)
        im = self.base.copy()
        g = np.zeros((480, 270, 3), np.uint8)
        mid = center + centres @ rot * scale
        # Nebulae stay centred on their own class of entities as the camera advances.
        for j, (x, y) in enumerate(np.int32(mid / 4)):
            if subpixel:
                h0,w0 = self.nebula[j].shape[:2]
                cx,cy = mid[j]/4
                affine = np.array([[135*scale/w0,0,cx-67.5*scale],
                                   [0,101*scale/h0,cy-50.5*scale]])
                g = cv.add(g,cv.warpAffine(self.nebula[j],affine,(270,480)))
                continue
            w = int(135 * scale)
            h = int(101 * scale)
            x -= w // 2
            y -= h // 2
            l = max(0, x)
            r = min(270, x + w)
            top = max(0, y)
            bot = min(480, y + h)
            if l >= r or top >= bot:
                continue
            fog = cv.resize(self.nebula[j], (w, h))
            v = g[top:bot, l:r]
            v[:] = cv.add(v, fog[top - y : bot - y, l - x : r - x])
        im = cv.addWeighted(im, 1, cv.resize(g, (W, H)), 0.92 - 0.66 * quiet, 0)
        x, y, z = self.stars.T
        mag = 1 + dive * (0.13 + 1.9 * z * z)
        pos = np.int32(
            np.stack(
                [
                    ((x - 0.5) * W * mag + 520 + sin(t * 0.2) * z * 92) % W,
                    ((y - 0.5) * H * mag + 845 - t * (1 + 4 * z)) % H,
                ],
                1,
            )
        )
        dust = np.zeros_like(im)
        light = 15 + 187 * z**3 * (0.71 + 0.28 * np.sin(1.4 * t + x * 40))
        dust[pos[:, 1], pos[:, 0]] = np.uint8(light[:, None] * [0.78, 0.92, 1])
        for j in range(0, len(z), 24):
            c = tint(WHITE, light[j] / 260)
            dot(dust, pos[j], int(1 + 2 * z[j]), c)
            if 0.01 < dive < 0.99:
                ln(
                    dust,
                    pos[j],
                    pos[j] + (pos[j] - center) * 0.073 * z[j] * sin(dive * pi),
                    c,
                )
        im = cv.add(im, dust)
        layer = np.zeros_like(im)
        left, right = self.edges.T
        # A short traveling pulse fans out only along actual incident relationships.
        for sel, col, width in [
            (~self.show, (7, 12, 20), 1),
            (self.show & (self.n < 5), (20, 39, 50), 1),
            (self.n >= 5, (39, 73, 90), 2),
        ]:
            if sel.any():
                points = fixed if subpixel else pt
                cv.polylines(layer, points[self.edges[sel]], False, col, width, cv.LINE_AA, 8 if subpixel else 0)
        visible = np.flatnonzero(
            (pt[:, 0] > 0) & (pt[:, 0] < W) & (pt[:, 1] > 0) & (pt[:, 1] < H)
        )
        for j in visible:
            col = self.colors[self.typ[j]]
            r = int(1.6 + 1.55 * self.r[j] + 0.85 * scale)
            if subpixel:
                cv.circle(layer,tuple(fixed[j]),r*256,tint(col,0.75),-1,cv.LINE_AA,8)
            else:
                dot(layer, pt[j], r, tint(col, 0.75))
            if r > 5:
                dot(layer, pt[j], r // 2, WHITE)
        fg = np.zeros_like(im)
        for u, (slot, strength) in lift.items():
            co = np.array(a) * (1 - slot) + np.array(b) * slot
            power = 1 if t < 3.0 else sm(strength * 3)
            col = tint(co, power)
            p = pt[u]
            rad = int(11 + strength * 7)
            dot(fg, p, rad, col)
            dot(fg, p, rad // 2, tint(WHITE, power))
            dot(fg, p, rad + 8, col, 2)
            # Keep earlier graph branches as thin spokes, away from the text below the diagram.
            touching = np.flatnonzero((left == u) | (right == u))
            touching = sorted(touching, key=lambda j: -self.n[j])
            count = 0
            for j in touching:
                v = right[j] if left[j] == u else left[j]
                delta = pt[v] - p
                if v in lift or not (0 < pt[v, 0] < W and 400 < pt[v, 1] < 1150):
                    continue
                if strength > 0.5 and (delta[1] > 5 or abs(pt[v, 0] - 503) < 280):
                    continue
                count += 1
                if count > 6:
                    break
                bright = 0.34 + 0.24 * (1 - strength)
                ln(layer, p, pt[v], tint(co, bright), 2)
                dot(layer, pt[v], 6, tint(co, 0.88))
                travel = (q - 0.13 * count - 1.1) / 1.55
                if 0 < travel < 1:
                    intensity = sin(travel * pi) * strength
                    ln(fg, p, p + delta * sm(travel), tint(co, 0.47 * intensity), 2)
                    dot(fg, p + delta * sm(travel), 5, tint(WHITE, intensity))
                    dot(fg, pt[v], 9, tint(co, intensity * 0.76), 2)
        # The featured link is precisely the same edge as the foreground caption.
        for j in range(max(i - 1, 0), min(i + 2, len(self.scenes))):
            u, v = self.scenes[j]
            age = t - j * self.beat
            alpha = (sm((age + 0.62) / 1.1) if j else 1) * (
                sm((self.beat + 0.49 - age) / 1.0) if j < len(self.scenes) - 1 else 1
            )
            if alpha <= 0:
                continue
            p = pt[u]
            d = pt[v] - p
            ln(fg, p, p + d, tint(a, 0.78 * alpha), 3)
            phase = sm((age + 0.37) / 1.62)
            dot(fg, p + phase * d, 7, tint(WHITE, alpha))
        leak = cv.resize(
            cv.GaussianBlur(
                cv.resize(layer, (270, 480), interpolation=cv.INTER_AREA), (9, 9), 2
            ),
            (W, H),
        )
        layer = cv.addWeighted(layer, 0.78, leak, 0.73, 0)
        dimmer = cv.addWeighted(
            self.mask, quiet * 0.67, self.mask, 0, 200 * (1 - quiet)
        )
        im = cv.add(im, cv.multiply(layer, dimmer, scale=1 / 255))
        halo = cv.resize(
            cv.GaussianBlur(
                cv.resize(fg, (270, 480), interpolation=cv.INTER_AREA), (15, 15), 3
            ),
            (W, H),
        )
        im = cv.add(im, cv.addWeighted(fg, 1, halo, 2.2, 0))
        opacity = 1 - sm((t - 1.03) / 0.72)
        if opacity:
            for j, (title, dy) in enumerate(zip(labels, [-87, -74, 95, -100, -94, 92])):
                x, y = mid[j]
                x = np.clip(x, 165, 855)
                y += dy
                if 380 < y < 1220:
                    roi = im[int(y) - 27 : int(y) + 27, int(x) - 114 : int(x) + 114]
                    roi[:] = cv.convertScaleAbs(roi, alpha=1 - 0.77 * opacity)
                    text(
                        im,
                        x,
                        y,
                        title,
                        34,
                        WHITE,
                        cap=220,
                        alpha=opacity * sm((y - 380) / 42) * sm((1220 - y) / 50),
                    )
            text(
                im,
                505,
                1211,
                "NF1 KNOWLEDGE GRAPH",
                26,
                WHITE,
                alpha=opacity,
                style="Bold",
            )
        return im
