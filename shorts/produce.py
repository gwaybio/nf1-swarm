#!/usr/bin/env python3
"""One-shot producer for NF1 Shorts: pre-flight guards -> voice-first narration -> render -> music -> Layer 1/2 validation."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "validation") not in sys.path:
    sys.path.insert(0, str(ROOT / "validation"))

import cover
import description
import graph_cache
import intro_mix
import narration
import private_upload
import render
import shorts
import story
import validate


def build_cfg(spec: dict) -> dict:
    scenes = []
    diag_cid = spec["links"]["k0"][4]
    for sc in spec["scenes"]:
        wt = textwrap.fill(sc["title"], 26)
        wc = textwrap.fill(sc["voice"], 29, break_on_hyphens=False)
        if len(wt.splitlines()) > 2:
            raise ValueError(f"Title exceeds 2 lines: {wt!r}")
        if len(wc.splitlines()) > 3:
            raise ValueError(f"Copy exceeds 3 lines: {wc!r}")
        support = sorted(set(sc["support"]))
        scenes.append(
            {
                "title": wt,
                "icon": sc["icon"],
                "voice": sc["voice"],
                "copy": wc,
                "link": sc.get("link", "k0"),
                "support": support,
                "extra": sorted(set(support) - {diag_cid}),
            }
        )
    return {
        "nodes": spec["nodes"],
        "links": spec["links"],
        "cuts": {
            "short": {
                "name": spec["code"],
                "question": spec["question"],
                "question_seconds": spec.get("question_seconds", 5),
                "theme": spec.get("theme", "aurora"),
                "scenes": scenes,
            }
        },
    }


def produce(spec_path: Path, dest: Path, *, jobs: int = 4, silent: bool = False, run_editorial: bool = False, run_review: bool = False) -> Path:
    import cv2
    import numpy as np

    spec = json.loads(spec_path.read_text())
    rev = graph_cache.current_revision()
    plan = graph_cache.snapshot(rev)

    # 1. Fast pre-flight checks (<0.1s) before touching ElevenLabs or FFmpeg
    cfg = build_cfg(spec)
    story.check_language(cfg["cuts"]["short"])
    story.check_spoken_budget(cfg["cuts"]["short"])
    story.check_quote_numbers(cfg, rev)

    # 1b. Optional cross-model Editorial Agent gate (BEFORE ElevenLabs or video render!)
    if run_editorial:
        import editorial_review

        ed = editorial_review.review_script(spec)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "editorial-review.json").write_text(json.dumps(ed, indent=2, ensure_ascii=False) + "\n")
        if ed["decision"] != "approve":
            raise ValueError(f"Editorial Agent requested revisions: {ed['summary']} | Edits: {ed['edits']}")
        print(f"Editorial Agent APPROVED: {ed['summary']}", flush=True)

    dest.mkdir(parents=True, exist_ok=True)
    story.finish(cfg, plan, rev, dest)

    render.HERE = dest
    render.cfg = json.loads((dest / "episode.json").read_text())
    render.graph = json.loads((dest / "graph.json").read_text())
    cut = render.cfg["cuts"]["short"]
    lines = narration.question_first(cut)
    (dest / "episode.json").write_text(json.dumps(render.cfg, indent=2, ensure_ascii=False))

    cv2.setNumThreads(1)
    render.prepare("short")
    out_dir = render.dest
    lead = render.cut["question_seconds"]
    (out_dir / "transcript.txt").write_text("\n\n".join(lines) + "\n")
    desc = description.compose(render.cfg, render.graph, render.cut, render.BEAT)
    body = private_upload.metadata(render.cut["question"], desc)
    (out_dir / "description.txt").write_text(desc)
    (out_dir / "metadata.json").write_text(json.dumps(body, indent=2, ensure_ascii=False))

    # 2. Voice-first timing check before encoding video
    clips = pcm = None
    if not silent:
        clips = narration.speak(lines)
        pcm = narration.prepare_voice(out_dir, lines, clips, render.shots, lead)
        (dest / "episode.json").write_text(json.dumps(render.cfg, indent=2, ensure_ascii=False))

    # 3. Preview storyboard + silent master video
    times = [3] + [lead + 6 * i + 3 for i in range(len(render.shots))]
    images = [
        cv2.resize(cv2.imdecode(np.frombuffer(render.draw(t * 30), np.uint8), 1), (243, 432), interpolation=cv2.INTER_AREA)
        for t in times
    ]
    if not cv2.imwrite(str(out_dir / "preview.png"), np.hstack(images)):
        raise ValueError("Preview write failed")

    silent_mp4 = out_dir / "silent.mp4"
    tmp = out_dir / "render.tmp.mp4"
    render.encode(tmp, SimpleNamespace(jobs=jobs))
    shorts.verify(tmp, False, render.total)
    tmp.replace(silent_mp4)

    # 4. Audio mix (ElevenLabs voice + ducked local MP3 music) & cover extraction
    if silent:
        final_mp4 = silent_mp4
    else:
        voice_mp4 = narration.mix(out_dir, lines, clips, pcm)
        shorts.verify(voice_mp4, True, render.total)
        track = intro_mix.choose(story.norm(spec["question"]), spec.get("track"))
        final_mp4 = intro_mix.mix_track(out_dir, out_dir, track, 0, shorts.verify, str(dest), seconds=render.total)
    cover.extract(final_mp4)

    # 5. Layer 1 validation (strict offline check)
    if not silent:
        r_rev, units, claims = validate.inspect(dest)
        print(f"Layer 1 PASS: {len(units)} units, {len(claims)} claims at {r_rev[:9]}", flush=True)

    # 6. Optional live Layer 2 GPT-6.3 Astra independent scientific review
    if run_review and not silent:
        rep = dest / "astra-review.json"
        if rep.exists():
            rep.unlink()
        res = subprocess.run([sys.executable, "-B", str(ROOT / "validation" / "review.py"), str(dest), "--review", str(rep)], check=False)
        print(f"Layer 2 Astra review exit={res.returncode} -> {rep}", flush=True)

    return final_mp4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="Episode spec JSON file")
    parser.add_argument("--dest", type=Path, required=True, help="Output episode version directory")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--editorial", action="store_true", help="Run independent Editorial Agent before narration/rendering")
    parser.add_argument("--review", action="store_true", help="Run live Layer 2 Astra quote review after rendering")
    args = parser.parse_args(argv)
    out = produce(args.spec, args.dest, jobs=args.jobs, silent=args.silent, run_editorial=args.editorial, run_review=args.review)
    print(f"PRODUCED: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
