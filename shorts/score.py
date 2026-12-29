"""Voice edit, subtitles and music mixer."""

import hashlib
import json
import subprocess
import wave
from pathlib import Path

import numpy as np
from beats import licensed_track, score

HERE = Path(__file__).resolve().parent
SR = 48000


def wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 2, SR, 0, "NONE", "NONE"))
        w.writeframes(np.int16(np.clip(x, -0.99, 0.99) * 32767).tobytes())


def sound(code, cut, out, span=6, track=None, offset=0, preset=None):
    shots = cut["scenes"]
    music = (
        licensed_track(track, span * len(shots), offset)
        if track
        else score(preset or cut["score"], span * len(shots))
    )
    wav(out / "music.wav", music)
    if not (HERE / f"voice/{code}0.mp3").exists():
        return False
    voice = np.zeros_like(music)
    record = json.loads((HERE / "voice/lines.json").read_text())
    subs = []

    def time(t):
        return f"00:{int(t // 60):02}:{int(t % 60):02},{int(t * 1000) % 1000:03}"

    for j, s in enumerate(shots):
        path = HERE / f"voice/{code}{j}.mp3"
        entry = record[path.name]
        if (
            entry["text"] != s["voice"]
            or entry["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()
        ):
            raise ValueError(f"Stale voice for {path}; update or remove voice files")

        def decode(speed):
            return np.frombuffer(
                subprocess.check_output(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-i",
                        str(path),
                        "-af",
                        f"atempo={speed}",
                        "-ac",
                        "1",
                        "-ar",
                        str(SR),
                        "-f",
                        "f32le",
                        "-",
                    ]
                ),
                dtype="<f4",
            )

        x = decode(1)
        speed = max(1, len(x) / (SR * (span - 0.58)))
        x = decode(speed)
        assert len(x) < (span - 0.27) * SR
        begin = j * span + 0.24
        offset = round(begin * SR)
        voice[offset : offset + len(x)] = (0.134 * x / np.std(x))[:, None]
        subs.append(
            f"{j + 1}\n{time(begin)} --> {time(begin + len(x) / SR)}\n{s['voice']}\n"
        )
    (out / "captions.srt").write_text("\n".join(subs))
    wav(out / "voice.wav", np.tanh(voice * 1.4))
    wav(out / "narrated.wav", 0.95 * np.tanh(voice * 1.48 + music * 0.50))
    return True
