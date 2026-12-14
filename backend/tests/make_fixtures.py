"""Builds real test media with FFmpeg: a 16:9 video with one off-centre face, a two-person video, and an SRT.
(No speech audio — real transcription needs Whisper weights — so tests drive the pipeline from the SRT.)"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from skimage import data


def _canvas(path: Path, faces: list[float], w=1280, h=720):
    bg = Image.new("RGB", (w, h), (28, 30, 36))
    face = Image.fromarray(data.astronaut()).resize((380, 380))
    for cx in faces:
        bg.paste(face, (int(cx * w - 190), 150))
    bg.save(path)


def _video(img: Path, out: Path, seconds: int, fps=30):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(fps), "-i", str(img),
                    "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000", "-t", str(seconds),
                    "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-c:a", "aac", "-b:a", "96k",
                    "-shortest", str(out)], check=True)


LINES = [
    "De ce nimeni nu vorbește despre asta? Hai să vă spun adevărul despre banii noștri.",
    "Acum zece ani am pierdut tot ce aveam și mi-am dat seama de ceva foarte important.",
    "Prima regulă este simplă: nu cheltui niciodată mai mult decât câștigi.",
    "Și totuși, 90% dintre oameni fac exact opusul în fiecare lună.",
    "Why does this matter so much for your future? Because small habits compound.",
    "I remember the day I opened my first savings account and felt completely lost.",
    "The biggest mistake you can make is waiting for the perfect moment to start.",
    "Haha, funny story: my first investment was a joke my friend told me about.",
    "Dar adevărul e că disciplina bate motivația de fiecare dată, fără excepție.",
    "Dacă ai de ales între confort și creștere, alege creșterea, chiar dacă doare.",
    "That is the secret nobody tells you: consistency beats intensity every single time.",
    "Într-o zi am înțeles că timpul este singura resursă pe care nu o poți recupera.",
]


def srt(path: Path, seconds: int = 180):
    cues, t, i = [], 1.0, 0
    n = 1
    while t < seconds - 8:
        text = LINES[i % len(LINES)]
        dur = max(4.0, len(text) / 15.0)
        cues.append((n, t, t + dur, text))
        t += dur + (3.2 if n == 4 else 0.35)  # one long pause to exercise silence removal
        i += 1
        n += 1

    def ts(x):
        h, r = divmod(x, 3600); m, s = divmod(r, 60)
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"

    path.write_text("\n".join(f"{n}\n{ts(a)} --> {ts(b)}\n{txt}\n" for n, a, b, txt in cues), encoding="utf-8")


def build(out: Path, seconds: int = 180) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    _canvas(out / "one.png", [0.72]); _canvas(out / "two.png", [0.27, 0.73])
    _video(out / "one.mp4", out / "one.mp4", 0) if False else None
    _video(out / "one.png", out / "single_face.mp4", seconds)
    _video(out / "two.png", out / "two_faces.mp4", seconds)
    srt(out / "talk.srt", seconds)
    return {"single": out / "single_face.mp4", "two": out / "two_faces.mp4", "srt": out / "talk.srt"}


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("fixtures")))
