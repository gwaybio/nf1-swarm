"""Generate changed voice lines only. The optional Edge CLI sends narration text online."""

import argparse
import concurrent.futures
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def generate(codes, voice=None, rate=None):
    cfg = json.loads((HERE / "episode.json").read_text())
    voice = voice or cfg["speaker"]
    rate = rate or cfg["rate"]
    directory = HERE / "voice"
    directory.mkdir(exist_ok=True)
    manifest = directory / "lines.json"
    record = json.loads(manifest.read_text()) if manifest.exists() else {}

    def line(job):
        name, scene = job
        path = directory / name
        script = scene["voice"]
        spoken = scene.get(
            "spoken", re.sub(r"\bNF1\b", "N F one", script).replace(" Ras", " Rass")
        )
        values = dict(text=script, spoken=spoken, voice=voice, rate=rate)
        old = record.get(name, {})
        if (
            path.exists()
            and all(old.get(k) == v for k, v in values.items())
            and old.get("sha256") == hashlib.sha256(path.read_bytes()).hexdigest()
        ):
            return name, old
        temp = path.with_suffix(".part.mp3")
        for attempt in range(3):
            try:
                subprocess.run(
                    [
                        "edge-tts",
                        "--voice",
                        voice,
                        "--rate=" + rate,
                        "--text",
                        spoken,
                        "--write-media",
                        str(temp),
                    ],
                    check=True,
                    timeout=55,
                )
                duration = float(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-show_entries",
                            "format=duration",
                            "-of",
                            "csv=p=0",
                            str(temp),
                        ]
                    )
                )
                assert duration > 0.6
                break
            except (subprocess.SubprocessError, ValueError, AssertionError):
                if attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))
        values.update(
            sha256=hashlib.sha256(temp.read_bytes()).hexdigest(), duration=duration
        )
        temp.replace(path)
        time.sleep(1.7)
        print(name, voice, duration, flush=True)
        return name, values

    jobs = [
        (f"{code}{j}.mp3", s)
        for code in codes or cfg["cuts"]
        for j, s in enumerate(cfg["cuts"][code]["scenes"])
    ]
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        for key, val in pool.map(line, jobs):
            record[key] = val
            manifest.write_text(json.dumps(record, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("codes", nargs="*")
    p.add_argument("--voice")
    p.add_argument("--rate")
    args = p.parse_args()
    generate(args.codes, args.voice, args.rate)
