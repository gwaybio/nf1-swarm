"""Procedural line drawings. These illustrations are not additional graph edges."""

from functools import lru_cache
from math import cos, pi, sin

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
WHITE = (247, 250, 255)
MUTED = (169, 192, 222)
THEMES = {
    "dawn": ((244, 181, 255), (99, 232, 251), (66, 28, 92), (11, 63, 87)),
    "aurora": ((76, 241, 233), (162, 141, 255), (8, 68, 92), (40, 18, 90)),
    "iris": ((255, 187, 119), (249, 127, 189), (79, 29, 85), (37, 44, 105)),
    "solar": ((147, 198, 255), (126, 255, 176), (17, 37, 105), (6, 70, 71)),
}
cv.setNumThreads(1)


def sm(t):
    return np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))


def dot(a, x, r, c, w=-1):
    cv.circle(a, tuple(np.int32(x)), r, c, w, cv.LINE_AA)


def ln(a, p, q, c, w=1):
    cv.line(a, tuple(np.int32(p)), tuple(np.int32(q)), c, w, cv.LINE_AA)


@lru_cache(384)
def letters(s, size, style):
    f = ImageFont.truetype(
        "/usr/share/fonts/truetype/lato/Lato-" + style + ".ttf", size
    )
    l, t, r, b = f.getbbox(s)
    pic = Image.new("L", (r - l + 8, b - t + 8))
    ImageDraw.Draw(pic).text((4 - l, 4 - t), s, font=f, fill=255)
    return np.array(pic, dtype="float32")[:, :, None] / 255


def text(a, x, y, s, size, c=WHITE, cap=850, style="Heavy", alpha=1):
    m = letters(s, size, style)
    while m.shape[1] > cap:
        size -= 1
        m = letters(s, size, style)
    if size < 24:
        raise ValueError("Shorten this label: " + s)
    h, w = m.shape[:2]
    x = round(x - w / 2)
    y = round(y - h / 2)
    roi = a[y : y + h, x : x + w]
    assert roi.shape[:2] == (h, w), s
    roi[:] = roi * (1 - m * alpha) + m * alpha * np.float32(c)


def icon(shape, t, theme):
    lines = []
    a, b = theme[:2]
    u = np.linspace(0, 2 * pi, 121)
    v = np.linspace(-1, 1, 121)

    def path(x, y, c=a, w=3, stars=0):
        lines.append((np.column_stack(np.broadcast_arrays(x, y)), c, w, stars))

    def ring(x, y, r, ry=None, c=a, w=3, stars=0):
        path(x + r * np.cos(u), y + (ry or r) * np.sin(u), c, w, stars)

    def pts(ps, c=a, w=3, stars=0):
        path(*np.array(ps).T, c, w, stars)

    if shape == 'deletion':
        # Schematic aligned DNA tracks. The last gene crosses the deletion boundary.
        for y in (-94, 94):
            spans = [(-341,341)] if y<0 else [(-341,-225),(215,341)]
            for left,right in spans:
                pts([(left,y),(right,y)], b, 4)
            for x,end in [(-327,-260),(-190,-55),(-25,45),(73,131),(163,285)]:
                if y>0 and x>=-225:
                    if end<=215:continue
                    x=215
                color=a if x==-190 else b
                for row in range(-23,24,5):
                    pts([(x,y+row),(end,y+row)],color,5)
        for x in (-225,215):
            pts([(x,-145),(x,138)],a,3)
        for x in range(-209,201,28):
            pts([(x,94),(x+11,94)],(105,110,136),3)
    elif shape in ("pair", "single"):
        for j, off in enumerate([-131, 131]):
            color = a if not j else b
            if j and shape == "single":
                color = (87, 87, 119)
            x = 65 * np.sin(5 * v + 0.6 * t)
            for sign in (-1, 1):
                path(
                    off + sign * x,
                    190 * v,
                    color,
                    5,
                    15 if not j or shape == "pair" else 0,
                )
            for k in range(0, 120, 6):
                pts([(off - x[k], 190 * v[k]), (off + x[k], 190 * v[k])], color, 2)
            if shape == "pair" or j == 0:
                for k in [-1, 0, 1]:
                    ring(off + 32 * k, 223, 7, c=color, w=4)
    elif shape == "half":
        for j, col in enumerate([a, b]):
            for row in range(4):
                for k in range(3):
                    x = -202 + 253 * j + k * 76
                    y = 141 - 89 * row
                    ring(x, y, 29, c=col if j == 0 or row < 2 else (75, 88, 111), w=3)
                    if j == 0 or row < 2:
                        ring(x, y, 19, c=col, w=9)
    elif shape in ["binary", "orbit"]:
        for i in range(3):
            q = 0.25 * t + i * pi / 3
            x = 235 * np.cos(u)
            y = (63 if shape == "orbit" else 115) * np.sin(u)
            path(
                x * cos(q) - y * sin(q),
                x * sin(q) + y * cos(q),
                [a, b, WHITE][i],
                2,
                40,
            )
        if shape == "binary":
            for e, c in [(-1, a), (1, b)]:
                for h in range(4):
                    ring(
                        e * 102 * cos(t * 0.35),
                        e * 82 * sin(t * 0.35),
                        21 + 9 * h,
                        c=c,
                        w=4,
                        stars=40 if h == 0 else 0,
                    )
        else:
            ring(0, 0, 76, c=b, stars=15)
            ring(0, 0, 96, c=a, w=1)
    elif shape == "dna":
        x = 232 * v
        z = v * 5.7 + t * 0.8
        y = 112 * np.sin(z)
        path(x + 0.25 * y, y - 0.42 * x, a, 5, 10)
        path(x - 0.25 * y, -y - 0.42 * x, b, 5, 10)
        for j in range(3, len(v), 5):
            pts(
                [
                    (x[j] + 0.25 * y[j], y[j] - 0.42 * x[j]),
                    (x[j] - 0.25 * y[j], -y[j] - 0.42 * x[j]),
                ],
                WHITE,
                2,
            )
    elif shape == "family":
        for x, y, c in [(-140, -119, a), (140, -119, b), (0, 139, a)]:
            ring(x, y, 56, c=c, w=4, stars=24)
            ring(x, y, 39, c=c, w=1)
        pts([(-140, -63), (-140, 0), (140, 0), (140, -63)], a, 3, 1)
        pts([(0, 0), (0, 83)], b, 4, 1)
    elif shape == "person":
        ring(0, -183, 41, 49, b, 3, 20)
        for e in [-1, 1]:
            pts(
                [
                    (0, -119),
                    (e * 69, -103),
                    (e * 88, -70),
                    (e * 117, 44),
                    (e * 98, 55),
                    (e * 63, -36),
                    (e * 57, 53),
                    (e * 61, 90),
                    (e * 39, 229),
                    (e * 17, 230),
                    (e * 9, 96),
                    (0, 75),
                ],
                a,
                3,
                1,
            )
            pts([(e * 69, -103), (0, -79), (e * 57, 53), (e * 9, 96)], b, 1)
        pts([(0, -120), (0, 75)], b, 3, 1)
    elif shape in ('six-spots', 'freckles'):
        count = 6 if shape == 'six-spots' else 29
        for j in range(count):
            phi = j * 2.4 + 0.025 * sin(t)
            radius = 202 * (j / count) ** 0.5
            x, y = radius * cos(phi), radius * sin(phi)
            r = (36 + j % 3 * 6) if count == 6 else (6 + j % 5)
            ring(x, y, r, r * 0.84, a, 4)
            ring(x, y, r * 0.84, r * 0.72, b, 2)
    elif shape == "spots":
        for j, (x, y, r) in enumerate(
            [(-118, -80, 77), (102, -113, 39), (77, 78, 104), (-130, 121, 28)]
        ):
            for size in [1, 0.91, 0.8]:
                rad = (
                    size
                    * r
                    * (1 + 0.09 * np.sin(3 * u + j + t * 0.16) + 0.035 * np.cos(5 * u))
                )
                path(
                    x + 1.24 * rad * np.cos(u),
                    y + rad * np.sin(u),
                    a if size == 1 else b,
                    3 if size == 1 else 1,
                    15 if size == 1 else 0,
                )
    elif shape == 'eyelids':
        for x,upper in [(-142,70),(142,15)]:
            path(x+123*v,70*(1-v*v),a,4,12)
            path(x+123*v,-upper*(1-v*v),a,5,12)
            # Stop the iris at the upper lid; these are not iris nodules.
            theta=np.arcsin(min(1,upper*.87/53))
            arc=np.linspace(-theta,pi+theta,100)
            path(x+53*np.cos(arc),53*np.sin(arc),b,4,8)
            ring(x,6,16,c=WHITE,w=3)
    elif shape == "eye":
        for e in [-1, 1]:
            path(273 * v, e * 146 * (1 - v * v), a, 4, 15)
        ring(0, 0, 130, c=b, w=3, stars=15)
        ring(0, 0, 60, c=WHITE, w=4)
        for q in u[::2] + t * 0.07:
            pts([(68 * cos(q), 68 * sin(q)), (119 * cos(q), 119 * sin(q))], b, 1)
        for q in [0.6, 1.05, 3.45, 4.95]:
            ring(95 * cos(q), 95 * sin(q), 11, c=a, w=6)
    elif shape in ('bowed','nonunion','break'):
        bend = 0 if shape=='break' else 97
        def shaft(q,side):
            return bend*(.5-q*q) + side*(29+39*np.abs(q)**5), 211*q
        for sign in (-1,1):
            limit = 0 if shape=='bowed' else .085
            q = np.linspace(limit,1,49)*sign
            for side in (-1,1):
                path(*shaft(q,side),a,5,16)
            x,y=shaft(sign,0)
            path(x+68*v,y+sign*(12+7*np.cos(5*v))*(1-v**2),a,5)
            if limit:
                x,y=shaft(sign*limit,0)
                path(x+29*v,y+8*np.sin(2*pi*v),b,5)
        if bend:
            path(-151+39*(1-v*v),211*v,b,4,20)
            path(-166+39*(1-v*v),211*v,b,3)
            for sign in (-1,1):ring(-158,211*sign,10,13,c=b)
        else:
            for sign in (-1,1):
                for angle in [-.55,0,.55]:
                    pts([(sign*r*cos(angle),r*sin(angle)) for r in (57,105+6*sin(t*2))],b,4)
    elif shape=='orbits':
        pts([(-193,48),(-214,-83),(-172,-169),(-90,-211),(0,-221),(90,-211),(172,-169),(214,-83),(193,48),(150,83),(118,174),(66,205),(-66,205),(-118,174),(-150,83),(-193,48)],a,5,2)
        for side in (-1,1):
            ring(side*100,-18,73,65,c=a,w=5)
            pts([(side*20,-73),(side*87,-107),(side*174,-85)],a,4)
            pts([(side*12,32),(side*31,86),(0,77)],a,3)
        pts([(-168,-47),(-144,-63),(-124,-12),(-148,27),(-169,8),(-168,-47)],b,8,1)
        path(85*v,126+9*(1-v*v),a,4)
    elif shape=='density':
        for side in (-1,1):
            x=side*137
            ring(x,0,120,165,c=a,w=6)
            step=36 if side<0 else 69
            for angle in [-.57,.61]:
                for offset in np.arange(-105,106,step):
                    p=offset+v*83*angle+7*np.sin(7*v+offset)
                    keep=(p/116)**2+v*v<1
                    path(x+p[keep],160*v[keep],b,4)
    elif shape == "spine":
        x = 64 * np.sin(v * 3.5)
        y = 224 * v
        path(x, y, b, 2)
        for j in range(0, 121, 8):
            q = 0.62 * cos(v[j] * 3.5)
            r = 50 - 11 * cos(v[j] * 3)
            pts(
                [
                    (x[j] + dx * cos(q) + dy * sin(q), y[j] - dx * sin(q) + dy * cos(q))
                    for dx, dy in [
                        (-r, -7),
                        (-0.5 * r, -11),
                        (0, -7),
                        (0.5 * r, -11),
                        (r, -7),
                        (0.8 * r, 10),
                        (-0.8 * r, 10),
                        (-r, -7),
                    ]
                ],
                a,
                2,
                3,
            )
    elif shape == 'artery':
        width=89-57*np.exp(-9*v*v)
        for side in (-1,1):
            path(210*v,side*width,a,6,14)
            path(210*v,side*(width+14),a,2,0)
        for j in range(10):
            x=2*((t*.29+j/10)%1)-1
            y=(89-57*np.exp(-9*x*x))*.49*sin(j*2.4+t)
            ring(210*x,y,10,c=b,w=5)
    elif shape == 'signal':
        for side in (-1,1):
            path(side*(70+135*v**4),182*v,a,5,15)
            for y in [-95,0,95]:
                ring(side*113,y,20,c=a,w=3)
        for j in range(8):
            f=(t*.52+j*.37)%1
            ring(115*f-58,30*j-105,5+4*sin(pi*f),c=b,w=4)
    elif shape == 'watermaze':
        ring(0,0,201,c=a,w=5)
        ring(0,0,214,c=b,w=2)
        ring(87,-84,32,c=b,w=6)
        q=(v+1)/2
        path(-127+214*q+32*np.sin(q*2*pi),95-179*q+36*np.sin(q*3*pi),a,3,10)
        f=(t*.32)%1
        ring(-127+214*f+32*sin(f*2*pi),95-179*f+36*sin(f*3*pi),10,c=WHITE,w=6)
    elif shape == 'focus':
        for radius in [53,115,176]:
            ring(0,0,radius,c=a,w=4)
        for angle in np.arange(4)*pi/2:
            pts([(r*cos(angle),r*sin(angle)) for r in [145,218]],b,6)
        ring(0,0,14+3*sin(2*t),c=b,w=8)
    elif shape == 'memory':
        for j in range(3):
            x=155*(j-1)
            pts([(x-62,-78),(x+62,-78),(x+62,78),(x-62,78),(x-62,-78)],a,4)
        ring(-155,0,33,c=b,w=5)
        pts([(-37,26),(0,-36),(37,26),(-37,26)],b,5)
        pts([(155,-39),(192,0),(155,39),(118,0),(155,-39)],b,5)
        path(155*v,119+44*(1-v*v),a,3,24)
    elif shape == 'bookmath':
        for sign in [-1,1]:
            path(sign*117*(v+1),-106-40*(1-v*v),a,5)
            path(sign*117*(v+1),144-40*(1-v*v),a,5)
            pts([(sign*234,-106),(sign*234,144)],a,5)
        pts([(0,-106),(0,144)],a,5)
        for y in [-54,-12,30,72]:path(-115+76*v,y-15*(1-v*v),b,4)
        for y in [0,1]:
            pts([(85,31*y-44),(154,31*y-44)],b,6)
        pts([(85,48),(154,48)],b,6);pts([(120,14),(120,82)],b,6)
    elif shape == "brain":
        for e in [-1, 1]:
            for j in range(5):
                z = 1 - j * 0.155
                phi = np.linspace(-pi / 2, pi / 2, 101)
                path(
                    e * (17 + z * (175 + 12 * np.sin(12 * phi)) * np.cos(phi) ** 0.65),
                    z * 202 * np.sin(phi) + 8 * np.sin(7 * phi),
                    a if j % 2 == 0 else b,
                    3,
                    20,
                )
            pts(
                [
                    (e * 17, -202),
                    (e * 12, -102),
                    (e * 28, -52),
                    (e * 14, 0),
                    (e * 23, 95),
                    (e * 17, 202),
                ],
                b,
                2,
                1,
            )
    elif shape == "cell":
        for j in range(5):
            r = (209 - j * 7) * (
                1 + 0.07 * np.cos(3 * u + t * 0.45) + 0.04 * np.sin(6 * u + t * 0.52)
            )
            path(
                1.09 * r * np.cos(u),
                r * np.sin(u),
                a if j < 2 else b,
                2,
                12 if j == 0 else 0,
            )
        for j in range(6):
            ring(18, 0, 76 - 8 * j, c=b, w=2, stars=24 if not j else 0)
        for q in u[::14] + 0.13 * t:
            ring(137 * cos(q), 129 * sin(q), 12, 8, a, 2)
    elif shape in ("pulse", "brake"):
        for r in [145, 196]:
            ring(0, 0, r, c=b, w=2, stars=15)
        for q in u[::2]:
            pts([(205 * cos(q), 205 * sin(q)), (216 * cos(q), 216 * sin(q))], a, 2)
        if shape == "brake":
            pts([(-90, -4), (90, -4)], a, 11, 1)
            pts([(0, -104), (0, 0)], a, 8)
            pts([(0, 16), (0, 91)], b, 1)
        else:
            path(266 * v, 104 * np.sin(v * 10 - t * 3) * np.exp(-4 * v**4), a, 5, 12)
    elif shape == "nerve":
        for j in range(7):
            y = 42 * np.sin(v * 4 + t * 0.4) + j * 9 - 27
            path(254 * v, y - v * 96, b if j % 2 else a, 2, 24 if not j else 0)
        for e in [-1, 1]:
            for g in [-1, 1]:
                pts(
                    [
                        (e * 149, -e * 28),
                        (e * 202, -e * 78 + g * 41),
                        (e * 235, -e * 94 + g * 82),
                        (e * 282, -e * 94 + g * 91),
                    ],
                    a,
                    2,
                    1,
                )
        for j in range(4):
            ring(6, -26, 82 - 9 * j, 67 - 7 * j, c=b, w=3, stars=20 if not j else 0)
    else:
        raise ValueError(shape)
    return lines
