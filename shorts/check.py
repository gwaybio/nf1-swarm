"""Decode actual deliverables and check frame count, audio, dimensions and pairing."""

import concurrent.futures
import hashlib
import json
import subprocess
import sys

import cv2
import numpy as np
from render import BEAT, FPS, HERE, cfg


def check(file):
    streams = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-count_frames",
                "-show_streams",
                "-of",
                "json",
                str(file),
            ]
        )
    )["streams"]
    video, sound = streams
    duration = len(cfg["cuts"][file.parent.name]["scenes"]) * BEAT
    assert (video["width"], video["height"], video["codec_name"], video["pix_fmt"]) == (
        1080,
        1920,
        "h264",
        "yuv420p",
    )
    assert int(video["nb_read_frames"]) == duration * FPS
    assert sound["codec_name"] == "aac" and sound["channels"] == 2
    assert all(abs(float(s["duration"]) - duration) < 0.045 for s in streams)
    pcm = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(file),
            "-vn",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "f32le",
            "-",
        ]
    )
    rms = np.std(
        np.frombuffer(pcm, dtype="<f4")[: duration * 16000].reshape(-1, 16000), axis=1
    )
    assert min(rms) > 0.001, file
    cap = cv2.VideoCapture(str(file))
    ok, first = cap.read()
    assert ok
    cap.set(cv2.CAP_PROP_POS_FRAMES, duration * FPS - 1)
    ok, last = cap.read()
    cap.release()
    assert ok
    assert np.array_equal(first, last), f"Loop frame mismatch: {file}"
    return dict(
        identical_loop_frames=True,
        file=file.name,
        seconds=duration,
        frames=int(video["nb_read_frames"]),
        bytes=file.stat().st_size,
        pcm_sha256=hashlib.sha256(pcm).hexdigest(),
    )


if __name__ == "__main__":
    files = []
    for key in sys.argv[1:] or cfg["cuts"]:
        files.append(HERE / "out" / key / f"{key}-music.mp4")
        if (HERE / "voice" / f"{key}0.mp3").is_file():
            files.append(HERE / "out" / key / f"{key}-narrated.mp4")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        result = list(pool.map(check, files))
    for key in {r["file"].split("-")[0] for r in result}:
        pair = [r for r in result if r["file"].startswith(key + "-")]
        assert len(pair) == len({r["pcm_sha256"] for r in pair})
    print(json.dumps(result, indent=2))
    (HERE / "out/verification.json").write_text(json.dumps(result, indent=2))
