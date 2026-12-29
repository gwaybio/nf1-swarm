"""Original looping dance scores. One 30 s cycle = 16 bars at 128 bpm.
All events wrap in sample space, including delay and reverb tails.
"""

import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

SR = 48000


def licensed_track(path, seconds, offset):
    # Local files only; never retrieve remote tracks or bundled playlists.
    path = Path(path).expanduser().resolve(strict=True)
    if path.suffix.lower() not in {
        ".mp3",
        ".wav",
        ".flac",
        ".aiff",
        ".ogg",
        ".m4a",
        ".aac",
    }:
        raise ValueError("Expected a local audio file")
    n = SR * seconds
    y = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-ss",
            str(offset),
            "-i",
            str(path),
            "-t",
            str(seconds + 0.25),
            "-vn",
            "-ar",
            str(SR),
            "-ac",
            "2",
            "-f",
            "f32le",
            "-",
        ]
    )
    x = np.frombuffer(y, "<f4").reshape(-1, 2).copy()
    if len(x) < SR or np.std(x) < 1e-6:
        raise ValueError(
            "Need at least one second of non-silent audio after the offset"
        )
    # Crossfade the previous cycle into the first 80 ms. Exact loops retain timing.
    if len(x) < n:
        fade = int(0.08 * SR)
        y = x.copy()
        w = np.linspace(0, 1, fade)[:, None]
        while len(x) < n + fade:
            x = np.vstack([x[:-fade], x[-fade:] * (1 - w) + y[:fade] * w, y[fade:]])
    overlap = min(len(x) - n, int(0.08 * SR))
    if overlap > 1:
        w = np.linspace(0, 1, overlap)[:, None]
        x[:overlap] = x[n : n + overlap] * (1 - w) + x[:overlap] * w
    else:
        env = np.linspace(0, 1, 480)[:, None]
        x[:480] *= env
        x[n - 480 : n] *= env[::-1]
    return x[:n] * 0.14 / np.std(x[:n])


def score(preset, seconds):
    key = "ABCD".index(preset)
    rng = np.random.default_rng(5150 + key)
    n = seconds * SR
    beat = seconds / (4 * round(seconds * 128 / 240))
    bars = round(seconds / (4 * beat))
    drums = np.zeros((n, 2))
    music = np.zeros_like(drums)
    lead = np.zeros_like(drums)

    def put(bus, when, x, pan=0):
        k = round(SR * beat * when) % n
        part = min(len(x), n - k)
        y = x[:, None] * np.sqrt([1 - pan, 1 + pan])
        bus[k : k + part] += y[:part]
        bus[: len(x) - part] += y[part:]

    def time(d):
        return np.arange(round(SR * d)) / SR

    def hz(m):
        return 440 * 2 ** ((m - 69) / 12)

    def noise(t, cut):
        return sosfilt(
            butter(2, cut, "highpass", fs=SR, output="sos"), rng.normal(size=len(t))
        )

    def note(bus, at, m, l, vol, kind, pan=0):
        dur = l * beat
        t = time(dur + 0.32)
        f = hz(m)
        p = 2 * np.pi * f * t
        env = np.minimum(1, t / 0.008) * np.exp(-np.maximum(t - dur, 0) * 26)
        if kind == "sub":
            y = np.tanh(
                1.6 * np.sin(p + 0.25 * np.exp(-28 * t))
                + 0.39 * np.sin(2 * p)
                + 0.17 * np.sin(3 * p)
            ) * np.exp(-1.8 * t)
        elif kind == "keys":
            y = (
                np.sin(p + 0.88 * np.sin(2 * p) * np.exp(-12 * t))
                + 0.4 * np.sin(1.003 * p)
                + 0.23 * np.sin(3 * p)
            ) * np.exp(-4.1 * t)
        elif kind == "string":
            p += 0.00052 * f * np.sin(2 * np.pi * 5.7 * t) * np.minimum(
                1, 6 * t
            ) - 0.48 * (1 - np.exp(-91 * t))
            y = sum(np.sin(h * p + 0.24 * h) * h**-1.28 for h in range(1, 10))
            y *= np.minimum(1, t / 0.026) * (0.5 + 0.5 * np.exp(-4 * t))
            y += 0.027 * noise(t, 3000) * np.exp(-20 * t)
        else:
            y = (
                np.sin(p + 1.9 * np.sin(p * 2.001) * np.exp(-15 * t))
                + 0.42 * np.sin(p * 1.006)
                + 0.24 * np.sin(2 * p)
            ) * np.exp(-6 * t)
        put(bus, at, vol * env * y, pan)

    roots = [[38, 34, 41, 36], [36, 43, 38, 41], [33, 41, 36, 43], [40, 36, 43, 38]][
        key
    ]
    voicings = [[0, 3, 7, 10, 14], [0, 4, 7, 11, 14]]
    riffs = [
        [(0, 2), (0.75, 4), (1.25, 3), (1.75, 2), (2.5, 1), (3, 2), (3.5, 0)],
        [(0.25, 1), (0.75, 3), (1, 2), (1.5, 4), (2.25, 3), (3, 2), (3.75, 1)],
        [(0, 3), (0.5, 1), (1.25, 2), (2, 4), (2.75, 3), (3.25, 1)],
        [(0, 0), (0.75, 2), (1, 4), (1.75, 3), (2.5, 2), (2.75, 1), (3.5, 2)],
    ]
    for b in range(bars):
        st = b * 4
        root = roots[b % 4]
        minor = root in [33, 38, 40] and not (key == 3 and root == 38)
        ch = voicings[0 if minor else 1]
        drop = b % 16 in [7, 12]
        # Broken kick patterns, octave bass answers, clap layers and swung hats.
        for h in (
            [0, 2.75]
            if drop
            else ([0, 1.75, 2.5, 3.5] if (key + b) % 3 == 1 else [0, 1, 2, 3])
        ):
            t = time(0.38)
            y = np.sin(
                2 * np.pi * (48 * t + 2.15 * (1 - np.exp(-t * 39)))
            ) * 0.82 * np.exp(-11 * t) + 0.085 * noise(t, 5700) * np.exp(-230 * t)
            put(drums, st + h, y)
        for h in (1, 3):
            for now in (0, 0.009, 0.018):
                t = time(0.19)
                put(
                    drums,
                    st + h + now / beat,
                    0.118 * noise(t, 1550) * np.exp(-t * (21 if now else 64)),
                    rng.uniform(-0.28, 0.28),
                )
            put(drums, st + h, 0.15 * np.sin(2 * np.pi * t * 185) * np.exp(-t * 30))
        for h in range(16):
            if h % 4 == 0 or (h % 2 and (h + key + b) % 3):
                continue
            t = time(0.115)
            put(
                drums,
                st + h / 4 + 0.032 * (h % 2),
                noise(t, 7200)
                * (0.084 if h % 4 == 2 else 0.04)
                * np.exp(-t * (32 if h % 4 == 2 else 73)),
                0.4 * (-1) ** (h // 2),
            )
        for h, k in [(0.5, 0), (1.34, 0), (1.79, 12), (2.5, 0), (3.3, 7)]:
            note(music, st + h, root + k, 0.39, 0.33 if not drop else 0.15, "sub")
        for h in [0, 2] if drop else [0.02, 0.76, 1.51, 2.52, 3.26]:
            for j in range(1, 5):
                note(
                    music,
                    st + h,
                    root + 12 + ch[j],
                    0.55 if drop else 0.29,
                    0.078,
                    "keys",
                    (-1) ** j * 0.43,
                )
        for j, (h, k) in enumerate(riffs[(key + b // 4) % 4]):
            if (drop or b % 4 == 3) and j > 3:
                continue
            m = root + 24 + ch[k]
            m = m - 12 if m > 78 else m
            note(
                lead,
                st + h,
                m,
                0.76 if j == 3 or drop else 0.32,
                0.176,
                "string" if (b // 4 + key) % 2 == 0 else "spark",
                0.14,
            )
            if j in [1, 4]:
                note(lead, st + h + 0.25, m - 12, 0.21, 0.13, "spark", -0.39)
        if b % 4 == 3:
            t = time(0.84)
            wash = noise(t, 2500) * np.sin(np.pi * t / 0.84) ** 3 * 0.043
            put(drums, st + 2.8, wash, 0.26)
            for j in range(4):
                note(
                    lead,
                    st + 3 + j / 4,
                    roots[(b + 1) % 4] + [12, 19, 24, 26][j],
                    0.18,
                    0.115,
                    "spark",
                    0.35 - j * 0.2,
                )
    for ch in range(2):
        lead[:, ch] += 0.29 * np.roll(
            lead[:, ch], round(SR * beat * (0.75 + 0.25 * ch))
        ) + 0.14 * np.roll(lead[:, ch], round(1.5 * SR * beat))
    duck = 1 - 0.53 * np.exp(-((np.arange(n) / SR) % beat) * 17)
    mix = np.tanh(drums + music * duck[:, None] + lead)
    # Soften only the outer 2 ms for codecs that pad at the join.
    taper = np.sin(np.linspace(0, np.pi / 2, 96))[:, None] ** 2
    mix[:96] *= taper
    mix[-96:] *= taper[::-1]
    return mix * 0.155 / np.std(mix)
