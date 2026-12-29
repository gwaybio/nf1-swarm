"""Run `uv run python /path/render.py A B C` from the shared project environment."""

import argparse
import json
import multiprocessing as mp
import re
import subprocess
from functools import lru_cache
from math import cos, pi, sin
from pathlib import Path

import cv2 as cv
import numpy as np
from brand import stamp
from score import sound
from sky import MUTED, WHITE, H, W, dot, icon, letters, ln, sm, text
from universe import Universe

HERE = Path(__file__).resolve().parent
FPS = 30
BEAT = 6
cfg = json.loads((HERE / "episode.json").read_text()) if (HERE / "episode.json").exists() else {}
graph = json.loads((HERE / "graph.json").read_text()) if (HERE / "graph.json").exists() else {}


def prepare(code):
    global cut, sky, theme, shots, dest, total
    opening.cache_clear()

    cut = cfg["cuts"][code]
    shots = cut["scenes"]
    total = len(shots) * BEAT + cut.get('question_seconds',0)
    for s in shots:
        # Editorial reminder, not a substitute for reviewing tone and the evidence.
        for field in ("title", "copy", "voice"):
            if re.search(
                r"(?:^|[.?!]\s+)(?:ask|try|contact|talk to|visit|follow|share|subscribe|call|make sure|consider|learn more|you should)\b",
                s[field],
                re.I,
            ):
                raise ValueError(
                    f"Education only: review possible directive: {s[field]}"
                )
        link = s["link"]
        left, right, k, verb, cid = cfg["links"][link]
        if graph["featured"].get(link) != [
            cfg["nodes"][left][0],
            k,
            cfg["nodes"][right][0],
            cid,
        ]:
            raise ValueError("Re-export the evidence for " + link)
        for ident in s.get("extra", []):
            assert ident in graph["evidence"]
    dest = HERE / "out" / code
    dest.mkdir(exist_ok=True, parents=True)
    sky = Universe(cfg, graph, cut, BEAT)
    theme = sky.theme
    notes = [
        cut["question"] + "  /  " + cut["name"],
        "",
        "NF1 Oracle · Graph snapshot " + graph["revision"],
        "Illustrations are schematic. Selected graph relationships are shown with study identifiers.",
        "",
    ]
    for j, s in enumerate(shots):
        notes.append(
            f"{j * BEAT:02}s  {s['title']}  |  {s['copy'].replace(chr(10), ' ')}"
        )
        if s.get("review_pmid"):
            notes.append(f"Pooled estimate · https://pubmed.ncbi.nlm.nih.gov/{s['review_pmid']}/")
        for cid in [cfg["links"][s["link"]][4]] + s.get("extra", []):
            r = graph["evidence"][cid]
            notes.append(
                f"{cid}  ·  {r['year']}  ·  https://pubmed.ncbi.nlm.nih.gov/{r['pmid']}/"
            )
    (dest / "sources.txt").write_text("\n".join(notes) + "\n")


def background(t):
    if not cut.get('smooth_intro') or t >= 4.5:
        return sky.draw(t)
    # Run the actual depth animation throughout the spoken question. Join
    # normal playback with matching velocity after the node lift settles.
    def exposure(time):
        flight = 1.13 + (time + cut['question_seconds']) * 0.325
        join = sm((time - 1.95) / 2.55)
        return sky.draw(flight * (1-join) + time * join)
    # Sample the graph only; keep the typography sharp.
    delta = 0.32 / FPS
    sides = cv.addWeighted(exposure(t-delta), .5, exposure(t+delta), .5, 0)
    return cv.addWeighted(sides, .6, exposure(t), .4, 0)


def scene(f):
    lead = cut.get('question_seconds',0)
    t = (f-lead*FPS) / FPS
    if t < 0:
        im = background(t)
        if cut.get('cover_intro') and f/FPS>1.05:
            import cover
            return cover.draw(im,f/FPS,cut,theme[0])
        stamp(im,theme[0],compact=True)
        text(im,505,192,cut['question'],38,theme[0],cap=840,style='Bold')
        return im
    i = int(t // BEAT)
    q = t % BEAT
    shot = shots[i]
    a, b = theme[:2]
    near = min(q, BEAT - q)
    fly = 1 - sm(near / 0.92)
    # Pre-roll the moving opening sky, never transform text or branding.
    remaining = (total * FPS - 1 - f) / FPS
    im = background(t)
    if remaining < 1.2:
        blend = float(sm((1.2 - remaining) / 0.96))
        im = cv.addWeighted(im, 1 - blend, background(-lead-remaining), blend, 0)
    enter = sm((t - 1.92) / 1.22)
    # Pull the outgoing star drawing toward the lens; the next rises from the same origin.
    in_f = sm(q / 0.72) if i else 1.0
    out_f = sm((BEAT - q) / 0.71) if i < len(shots) - 1 else 1.0
    opacity = in_f * out_f * sm(t / 0.32) * sm(remaining / 0.48)
    z = (
        0.9
        + 0.13 * sm(q / BEAT)
        + 0.68 * (1 - out_f)
        - 0.54 * (1 - in_f)
        - 0.42 * (1 - enter)
    )
    alpha = (1 - opacity) * (0.18 if q < 3 else -0.18)
    m = z * np.array([[cos(alpha), sin(alpha)], [-sin(alpha), cos(alpha)]])
    center = np.array([502, 738 + 49 * (1 - in_f) - 34 * (1 - out_f)])
    layer = np.zeros((780, 984, 3), np.uint8)
    offset = np.array([10, 350])
    c = center - offset
    phase = 2 * pi * t
    for j in range(3):
        start = int(119 * j + t * 6)
        cv.ellipse(
            layer,
            tuple(np.int32(c)),
            (317, 317),
            0,
            start,
            start + 83,
            (41, 66, 100),
            1,
            cv.LINE_AA,
        )
    count = shot.get('per_hundred')
    if count is not None:
        for n in range(100):
            xy = np.array([n % 10 - 4.5, n // 10 - 4.5]) * 43 @ m + c
            dot(layer, xy, max(2,round(14*z)), a if n<count else (55,72,102))
            if n<count:
                dot(layer, xy, max(1,round(7*z)), WHITE)
    structure=shot.get('structure')
    switch=shot['icon'].startswith('ras_')
    recruitment=shot['icon'].startswith('recruit_')
    switch=switch or recruitment
    if switch:layer.fill(0)
    if structure:
        import molecular
        layer.fill(0)
        molecular.draw(layer,structure,t,shot['show_site'])
    for poly, col, width, stride in ([] if count is not None or structure or switch else icon(shot["icon"], t, theme)):
        pts = np.int32(poly @ m + c)
        cv.polylines(layer, [pts], False, col, width, cv.LINE_AA)
        if stride:
            for j, p in enumerate(pts[::stride]):
                dot(layer, p, 4 + int(1.4 * sin(phase + j)), WHITE)
    smol = cv.resize(layer, (246, 195), interpolation=cv.INTER_AREA)
    bloom = cv.resize(
        cv.addWeighted(
            cv.GaussianBlur(smol, (9, 9), 2),
            1.32,
            cv.GaussianBlur(smol, (29, 29), 6),
            1.45,
            0,
        ),
        (984, 780),
    )
    roi = im[350:1130, 10:994]
    if switch:
        import molecular
        if recruitment:
            molecular.recruit(im,shot['icon'][8:],q,opacity*enter*sm((remaining-.96)/.68))
        else:
            molecular.switch(im,shot['icon'][4:],q,opacity*enter*sm((remaining-.96)/.68))
    if structure:
        bloom=cv.convertScaleAbs(bloom,alpha=.12)
        state='Both closed' if structure=='7PGR' else 'One open'
        label='PDB '+structure+'   •   '+state+('   •   Gold: Ras contact site' if shot['show_site'] else '')
        if structure=='6V65':
            label='Crystal structure   •   PDB 6V65   •   Protein regions'
            for x,name,col in [(224,'SPRED1',(99,232,251)),(502,'Neurofibromin',(255,157,107)),(790,'KRAS',(255,227,109))]:
                text(im,x,443,name,35,col,alpha=opacity*enter*sm((remaining-.96)/.68))
        text(im,502,976,label,30,WHITE,cap=830,alpha=opacity*enter*sm((remaining-.96)/.68))
    if shot['icon']=='deletion':
        layer=cv.convertScaleAbs(layer,alpha=.74)
        bloom=cv.convertScaleAbs(bloom,alpha=.12)
    roi[:] = cv.addWeighted(roi, 1, cv.add(layer, bloom), opacity * enter * sm((remaining - 0.96) / 0.68), 0)
    if shot['icon']=='deletion':
        fade=opacity*sm((q-.4)/.45)
        text(im,502,496,'Before deletion',40,WHITE,style='Bold',alpha=fade)
        text(im,502-122*z,738-94*z-76,'NF1',36,a,style='Bold',alpha=fade)
        text(im,502,727,'Missing DNA',40,a,style='Bold',alpha=fade)
        text(im,502,917,'After deletion',40,WHITE,style='Bold',alpha=fade)
        text(im,502,968,'Each block is a gene • not to scale',27,MUTED,alpha=fade)
    if shot["icon"] == "half":
        for side, label in enumerate(["Two copies", "One working copy"]):
            text(im, 375 + side * 253, 948, label, 27, WHITE, cap=241, alpha=opacity)
    reminder = cut.get('question_header', 'question' in cut)
    stamp(im, a, compact=reminder)
    if reminder:
        text(im, 505, 192, cut['question'], 38, a, cap=840, style='Bold')
    heading = shot["title"]
    if reminder and not i and re.sub(r'\s+', '', heading).casefold() == re.sub(r'\s+', '', cut['question']).casefold():
        heading = cut.get('opening_heading', 'NF1 in focus')
    title = heading.split("\n")
    for idx, part in enumerate(title):
        text(
            im,
            505,
            (311 if reminder else 294)
            + 70 * (idx - (len(title) - 1) / 2)
            + 29 * (1 - in_f)
            - 29 * (1 - out_f),
            part,
            (106 if i == 0 and not reminder else 83) if len(title) == 1 else 64,
            cap=825,
            alpha=opacity,
        )
    # Between measures, the outgoing constellation collapses into the next silhouette.
    if not structure and not switch and near < 0.89 and not (i == 0 and q < 3 or i == len(shots) - 1 and q > 3) and not shots[i+(1 if q>3 else -1)]['icon'].startswith(('ras_','recruit_')):
        j = i if q > 3 else i - 1
        mix = sm((q - BEAT + 0.89 if q > 3 else q + 0.89) / 1.78)

        def sample(n):
            raw = np.vstack([obj[0] for obj in icon(shots[n]["icon"], t, theme)])
            return raw[np.linspace(0, len(raw) - 1, 170).astype(int)]

        phi = 2 * pi * mix
        pts = sample(j) * (1 - mix) + sample(j + 1) * mix
        pts = pts @ np.array([[cos(phi), -sin(phi)], [sin(phi), cos(phi)]]) * (
            1 - 0.68 * sin(mix * pi)
        ) + [502, 738]
        sparks = np.zeros_like(im)
        for idx, pt in enumerate(pts):
            dot(sparks, pt, 2 + idx % 3, [a, b, WHITE][idx % 3])
        shine = cv.resize(
            cv.GaussianBlur(
                cv.resize(sparks, (270, 480), interpolation=cv.INTER_AREA), (9, 9), 1.4
            ),
            (W, H),
        )
        im = cv.addWeighted(
            im, 1, cv.addWeighted(sparks, 1, shine, 3, 0), float(fly), 0
        )
    left, right, k, verb, cid = cfg["links"][shot["link"]]
    cx = 502
    yy = 1100
    prog = sm((q + 0.04) / 1.09)
    lo = 247
    hi = 757
    painter = im.copy()
    ln(painter, [lo, yy], [hi, yy], (62, 89, 110), 2)
    ln(painter, [lo, yy], [lo + (hi - lo) * prog, yy], a, 3)
    if prog > 0.8:
        cv.fillConvexPoly(
            painter,
            np.int32([(hi - 33, yy), (hi - 52, yy - 10), (hi - 52, yy + 10)]),
            a,
            cv.LINE_AA,
        )
    for j, (key, x, col) in enumerate([(left, lo, a), (right, hi, b)]):
        r = 17 + int(2 * cos(phase * 0.5 + j))
        dot(painter, (x, yy), r + 8, col, 2)
        dot(painter, (x, yy), r, col)
        dot(painter, (x, yy), 8, WHITE)
        text(painter, x, yy + 78, cfg["nodes"][key][1], 39, WHITE, cap=388)
    text(painter, cx, yy - 41, verb, 31, a, cap=351, style="Bold")
    edge_alpha = opacity * sm((t - 2.63) / 0.52) * sm((remaining - 0.96) / 0.68)

    im = cv.addWeighted(painter, edge_alpha, im, 1 - edge_alpha, 0)
    lines = shot["copy"].split("\n")
    size = 54
    while max(letters(v, size, "Bold").shape[1] for v in lines) > 850:
        size -= 1
    if size < 40:
        raise ValueError(shot["copy"])
    onset = shot.get('speech_start', 0.30 if 'question' in cut else None)
    if onset is None and shot.get('line_starts'):
        onset = shot['line_starts'][0]
    if onset is not None:
        # One stationary sentence and citation block, keyed to the first spoken word.
        copy_alpha = sm((q - onset + 0.08) / 0.14) * sm(remaining / 0.21) * sm((BEAT - q) / 0.22)
        copy_y = 1358
    else:
        copy_alpha = opacity
        copy_y = 1358 + 25 * (1 - in_f)
    for j, v in enumerate(lines):
        text(
            im,
            cx,
            copy_y + (j - (len(lines) - 1) / 2) * 67,
            v,
            size,
            WHITE,
            style="Bold",
            alpha=copy_alpha,
        )
    refs = shot.get("support") or shot.get("extra") or [cid]
    src = graph["evidence"][refs[0]]
    citation = "PMID " + src["pmid"] + "   /   " + refs[0]
    if shot.get("source_label"):
        citation = shot["source_label"]
    elif shot.get("review_pmid"):
        citation = "Pooled estimate   /   PMID " + shot["review_pmid"]
    elif len(refs) > 1:
        citation = "   ·   ".join(refs)
    if cut.get('citation_style', 'graph-key-pilot' if 'short' in cfg['cuts'] else '') == 'graph-key-pilot':
        label = 'Claim: ' if len(refs) == 1 else 'Claims: '
        if shot.get('source') == 'DermNet':
            label = 'Definition: DermNet   ·   Related claim: '
        if shot.get('reference'):
            label = shot['reference'] + '   ·   Related: '
        if shot.get('review_pmid'):
            label = 'Related claims: '
            text(im, cx, 381 + 29 * (out_f - in_f), 'Estimate: ' + shot['source_label'],
                 29, MUTED, style='Bold', alpha=opacity)
        text(im, cx, copy_y + 144, label + ', '.join(refs), 32, WHITE,
             style='Bold', alpha=copy_alpha)
        text(im, cx, copy_y + 182, 'NF1 Knowledge Graph', 27, a,
             style='Bold', alpha=copy_alpha)
        text(im, cx, 1147, 'Claim: ' + cid, 24, a, style='Regular', alpha=edge_alpha)
    else:
        text(
            im,
            cx,
            1511,
            citation,
            27,
            MUTED,
            style="Bold",
            alpha=opacity,
        )
    progress = sm(t / 0.32) * sm(remaining / 0.6)
    if progress < 1:
        strip = im[1568:1585].copy()
    for j in range(len(shots)):
        step = 620 / len(shots)
        x = 192 + step * j
        ln(im, [x, 1576], [x + step - 14, 1576], (51, 70, 101), 4)
        if j <= i:
            ln(
                im,
                [x, 1576],
                [x + (step - 14) * (q / BEAT if j == i else 1), 1576],
                a,
                4,
            )
    if progress < 1:
        im[1568:1585] = cv.addWeighted(im[1568:1585], progress, strip, 1-progress, 0)
    return im


@lru_cache(1)
def opening():
    return scene(0)


def draw(f):
    im = opening() if f in (0, total * FPS - 1) else scene(f)
    return cv.imencode(".jpg", cv.cvtColor(im, cv.COLOR_RGB2BGR), [1, 96])[1].tobytes()


def render(code, opt):
    prepare(code)
    if opt.preview:
        for i in range(len(shots)):
            (dest / f"shot{i}.jpg").write_bytes(draw((i * BEAT + 3) * FPS))
        return
    if getattr(opt, 'picture_only', False):
        encode(dest / 'silent.mp4', opt)
        return
    has_voice = sound(
        code, cut, dest, track=opt.track, offset=opt.offset, preset=opt.preset
    )
    video = dest / "silent.mp4"
    if opt.remix:
        established = dest / f"{code}-music.mp4"
        if not established.exists():
            raise ValueError("Render this cut first")
        mux(code, established, has_voice, opt)
        return
    encode(video, opt)
    mux(code, video, has_voice, opt)
    video.unlink()


def encode(video, opt):
    print("Encoding", total * FPS, "frames", flush=True)
    with mp.get_context("fork").Pool(opt.jobs) as pool:
        args = [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "image2pipe",
            "-framerate",
            str(FPS),
            "-vcodec",
            "mjpeg",
            "-i",
            "-",
            "-threads",
            str(opt.jobs),
            "-vf",
            "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
            "-colorspace",
            "bt709",
            "-c:v",
            "libx264",
            "-qp",
            "19",
            "-g",
            str(total * FPS - 1),
            "-sc_threshold",
            "0",
            "-preset",
            "fast",
            "-an",
            str(video),
        ]
        proc = subprocess.Popen(args, stdin=subprocess.PIPE)
        for data in pool.imap(draw, range(total * FPS)):
            proc.stdin.write(data)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError('Video encoding failed')


def mux(code, video, has_voice, opt):
    if opt.clean:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(video),
                "-map",
                "0:v",
                "-c:v",
                "copy",
                "-an",
                "-movflags",
                "+faststart",
                str(dest / f"{code}-silent.mp4"),
            ],
            check=True,
        )
    for mode in (["music", "narrated"] if has_voice else ["music"]) + (
        ["voice"] if opt.clean and has_voice else []
    ):
        name = f"{code}-{mode}"
        if opt.remix and mode != "voice":
            name += "-remix"
        target = dest / (name + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(video),
                "-i",
                str(dest / (mode + ".wav")),
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-c:v",
                "copy",
                "-af",
                "loudnorm=I=-15:TP=-1.5:LRA=9",
                "-ar",
                "48000",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-metadata",
                "title=NF1 Oracle | " + cut["question"] + " | " + cut["name"],
                "-movflags",
                "+faststart",
                str(target),
            ],
            check=True,
        )
        print(target, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cuts", nargs="*")
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--track", type=Path, help="Authorized local audio file")
    parser.add_argument("--offset", type=float, default=0)
    parser.add_argument("--preset", choices=list("ABCD"))
    parser.add_argument(
        "--remix", action="store_true", help="Use existing video. Do not render frames."
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Export silent and voice-only copies for app music.",
    )
    parser.add_argument(
        "--speak",
        action="store_true",
        help="Refresh changed voice lines using the online Edge CLI",
    )
    parser.add_argument(
        "--voice", help="Override the configured speaker and refresh narration"
    )
    parser.add_argument("--rate", help="Optional CLI voice rate, e.g. --rate=-4%%")
    opt = parser.parse_args()
    if opt.speak or opt.voice or opt.rate:
        from speak import generate

        generate(opt.cuts, opt.voice, opt.rate)
    for code in opt.cuts or list(cfg["cuts"]):
        render(code, opt)
