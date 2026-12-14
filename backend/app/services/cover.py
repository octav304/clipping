"""Cover image (thumbnail) of a rendered clip: a frame chosen by the creator, or automatically the sharpest well-lit one."""
from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from ..config import get_settings
from . import media

S = get_settings()


def _gray_frame(path: Path, t: float, w: int = 270) -> np.ndarray | None:
    h = w * 16 // 9
    r = subprocess.run([S.ffmpeg_bin, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={w}:{h}",
                        "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, timeout=60)
    if r.returncode != 0 or len(r.stdout) != w * h:
        return None
    return np.frombuffer(r.stdout, np.uint8).reshape(h, w)


def frame_score(g: np.ndarray) -> float:
    """Sharpness (variance of the Laplacian) with penalties for too-dark / washed-out frames."""
    sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    mean = float(g.mean())
    if mean < 30 or mean > 235:
        sharp *= 0.2
    elif mean < 50:
        sharp *= 0.6
    return sharp


def pick_cover_time(path: Path, duration: float, samples: int = 9) -> float:
    """Best frame time inside the clip: skip the first/last moments (fades, cut-offs)."""
    lo, hi = min(0.8, duration * 0.1), max(duration - 0.5, duration * 0.9)
    best_t, best = min(1.0, duration / 2), -1.0
    for i in range(samples):
        t = lo + (hi - lo) * i / max(1, samples - 1)
        g = _gray_frame(path, t)
        if g is None:
            continue
        sc = frame_score(g)
        if sc > best:
            best, best_t = sc, t
    return round(best_t, 2)


def extract_cover(path: Path, t: float, dest: Path, width: int | None = None) -> Path:
    vf = ["-vf", f"scale={width}:-2"] if width else []
    r = subprocess.run([S.ffmpeg_bin, "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1", *vf, "-q:v", "2", str(dest)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not dest.exists():
        raise media.MediaError(f"Could not extract the cover frame: {r.stderr.strip()[-200:]}")
    return dest
