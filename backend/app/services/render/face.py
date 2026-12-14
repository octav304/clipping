"""Face detection + tracking + lightweight active-speaker heuristic.

Detector: OpenCV Haar cascade (bundled with opencv-python 4.x). If `assets/models/yunet.onnx` exists, YuNet
is used instead. "Active speaker" = the tracked face whose mouth region changes most between samples
(smoothed, with hysteresis). It is a heuristic, not audio-visual diarization.
"""
from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ...config import BACKEND_ROOT
from ...jobs.queue import JobContext

log = logging.getLogger("clipfactory.face")
YUNET = BACKEND_ROOT / "assets" / "models" / "yunet.onnx"


@dataclass
class Track:
    id: int
    pts: list[tuple[float, float, float, float, float]] = field(default_factory=list)  # t,cx,cy,w,h (normalised)
    speak: list[tuple[float, float]] = field(default_factory=list)  # t, smoothed mouth-motion
    _patch: np.ndarray | None = None
    _ema: float = 0.0

    @property
    def n(self) -> int:
        return len(self.pts)


@dataclass
class FaceAnalysis:
    duration: float
    samples: int
    frames_with_faces: int
    tracks: list[Track]
    detector: str

    @property
    def coverage(self) -> float:
        return self.frames_with_faces / self.samples if self.samples else 0.0


class _Detector:
    def __init__(self):
        self.kind = "haar"
        self.yn = None
        if YUNET.exists():
            try:
                self.yn = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.7)
                self.kind = "yunet"
            except Exception as e:  # noqa: BLE001
                log.warning("YuNet unavailable (%s) — using Haar", e)
        if self.kind == "haar":
            path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_alt2.xml"
            self.cascade = cv2.CascadeClassifier(str(path))
            if self.cascade.empty():
                raise RuntimeError(
                    "OpenCV face cascades are missing. Install opencv-python-headless<5 (OpenCV 5 builds do not bundle them)."
                )

    def detect(self, bgr: np.ndarray) -> list[tuple[float, float, float, float]]:
        h, w = bgr.shape[:2]
        if self.kind == "yunet":
            self.yn.setInputSize((w, h))
            _, faces = self.yn.detect(bgr)
            return [(f[0] / w, f[1] / h, f[2] / w, f[3] / h) for f in (faces if faces is not None else [])]
        scale = min(1.0, 640 / w)
        g = cv2.cvtColor(cv2.resize(bgr, None, fx=scale, fy=scale) if scale < 1 else bgr, cv2.COLOR_BGR2GRAY)
        g = cv2.equalizeHist(g)
        gh, gw = g.shape
        found = self.cascade.detectMultiScale(g, scaleFactor=1.1, minNeighbors=5, minSize=(int(gh * 0.06), int(gh * 0.06)))
        return [(x / gw, y / gh, ww / gw, hh / gh) for (x, y, ww, hh) in found]


_det: _Detector | None = None


def _detector() -> _Detector:
    global _det
    if _det is None:
        _det = _Detector()
    return _det


def analyze(video: Path, start: float, end: float, ctx: JobContext | None = None, sample_fps: float = 3.0,
            progress_base: float = 0.0, progress_span: float = 1.0) -> FaceAnalysis:
    det = _detector()
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV could not open {video} for face analysis.")
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, start) * 1000)
        step = 1.0 / sample_fps
        next_t = start
        tracks: list[Track] = []
        samples = with_faces = 0
        while True:
            if not cap.grab():
                break
            t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            if t > end:
                break
            if t + 1e-3 < next_t:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                continue
            next_t = t + step
            samples += 1
            if ctx:
                ctx.progress(progress_base + progress_span * min(1.0, (t - start) / max(end - start, 0.1)), "Tracking faces")
            faces = det.detect(frame)
            if faces:
                with_faces += 1
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gh, gw = gray.shape
            used: set[int] = set()
            for (x, y, w, h) in sorted(faces, key=lambda f: -f[2] * f[3]):
                cx, cy = x + w / 2, y + h / 2
                best, bd = None, 0.15
                for tr in tracks:
                    if tr.id in used or not tr.pts:
                        continue
                    d = ((tr.pts[-1][1] - cx) ** 2 + (tr.pts[-1][2] - cy) ** 2) ** 0.5
                    if d < bd and t - tr.pts[-1][0] < 2.0:
                        best, bd = tr, d
                if best is None:
                    best = Track(id=len(tracks))
                    tracks.append(best)
                used.add(best.id)
                x0, x1 = int(x * gw), int((x + w) * gw)
                y0, y1 = int((y + h * 0.55) * gh), int((y + h) * gh)
                patch = None
                if x1 > x0 + 4 and y1 > y0 + 4:
                    patch = cv2.resize(gray[max(0, y0):y1, max(0, x0):x1], (32, 16)).astype(np.float32)
                motion = 0.0
                if patch is not None and best._patch is not None:
                    motion = float(np.abs(patch - best._patch).mean())
                best._patch = patch
                best._ema = 0.6 * best._ema + 0.4 * motion
                best.pts.append((t, cx, cy, w, h))
                best.speak.append((t, best._ema))
        return FaceAnalysis(end - start, samples, with_faces, [t for t in tracks if t.n >= 2], det.kind)
    finally:
        cap.release()


# ----------------------------------------------------------------- path planning
def _median_smooth(vals: list[float], k: int = 5) -> list[float]:
    out = []
    for i in range(len(vals)):
        seg = vals[max(0, i - k // 2): i + k // 2 + 1]
        out.append(statistics.median(seg))
    return out


def speaker_series(fa: FaceAnalysis, step: float = 0.34) -> list[tuple[float, float, float]]:
    """(t, cx, cy) of the 'main' face over time. Chooses the most active mouth, with hysteresis,
    falling back to the largest face when nobody is clearly speaking."""
    if not fa.tracks:
        return []
    t0 = min(tr.pts[0][0] for tr in fa.tracks)
    t1 = max(tr.pts[-1][0] for tr in fa.tracks)
    out: list[tuple[float, float, float]] = []
    current: Track | None = None
    switch_since: dict[int, float] = {}
    t = t0
    while t <= t1 + 1e-6:
        cands = []
        for tr in fa.tracks:
            nearest = min(tr.pts, key=lambda p: abs(p[0] - t))
            if abs(nearest[0] - t) <= 1.0:
                sp = min(tr.speak, key=lambda p: abs(p[0] - t))[1]
                cands.append((tr, nearest, sp))
        if cands:
            if current is None or all(c[0].id != current.id for c in cands):
                current = max(cands, key=lambda c: (c[2], c[1][3] * c[1][4]))[0]
                switch_since.clear()
            else:
                cur_sp = next(c[2] for c in cands if c[0].id == current.id)
                other = max((c for c in cands if c[0].id != current.id), key=lambda c: c[2], default=None)
                if other and other[2] > max(1.6 * cur_sp, cur_sp + 2.0):
                    switch_since.setdefault(other[0].id, t)
                    if t - switch_since[other[0].id] >= 0.9:
                        current = other[0]
                        switch_since.clear()
                else:
                    switch_since.clear()
            p = next(c[1] for c in cands if c[0].id == current.id)
            out.append((t, p[1], p[2]))
        t += step
    if not out:
        return []
    xs = _median_smooth([o[1] for o in out])
    ys = _median_smooth([o[2] for o in out])
    return [(o[0], x, y) for o, x, y in zip(out, xs, ys)]


def camera_keyframes(series: list[tuple[float, float, float]], clip_len: float, crop_frac: float, axis_vals: int = 1,
                     idx: int = 1, max_keys: int = 48) -> list[tuple[float, float]]:
    """Convert a noisy target series into a calm camera path: hold still inside a dead-band, then ease
    to the new position. Returns [(t, centre)] in normalised source units (centre of the crop window)."""
    if not series:
        return [(0.0, 0.5)]
    half = crop_frac / 2
    clampc = lambda c: min(max(c, half), 1 - half)  # noqa: E731
    dead = 0.14 * crop_frac
    while True:
        pos = clampc(series[0][idx])
        keys = [(0.0, pos)]
        t_last = 0.0
        for row in series:
            t, want = row[0], clampc(row[idx])
            if abs(want - pos) > dead and t >= t_last:
                jump = abs(want - pos) > 0.5 * crop_frac
                dur = 0.28 if jump else 0.6
                keys.append((t, pos))
                keys.append((t + dur, want))
                pos, t_last = want, t + dur
        if len(keys) <= max_keys or dead > crop_frac:
            break
        dead *= 1.4
    keys = [(min(max(t, 0.0), clip_len), c) for t, c in keys]
    dedup: list[tuple[float, float]] = []
    for t, c in keys:
        if dedup and t <= dedup[-1][0]:
            t = dedup[-1][0] + 1e-3
        dedup.append((t, c))
    return dedup


def two_person_positions(fa: FaceAnalysis) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    """((cx, cy, face_h) of the left person, same for the right person) from the two most-present tracks,
    or None if fewer than two separate faces were tracked."""
    tr = sorted(fa.tracks, key=lambda t: -t.n)[:2]
    if len(tr) < 2:
        return None
    people = sorted(((statistics.median(p[1] for p in t.pts), statistics.median(p[2] for p in t.pts),
                      statistics.median(p[4] for p in t.pts)) for t in tr), key=lambda p: p[0])
    if people[1][0] - people[0][0] < 0.12:
        return None
    return people[0], people[1]


def vertical_center(fa: FaceAnalysis) -> float | None:
    if not fa.tracks:
        return None
    main = max(fa.tracks, key=lambda t: t.n)
    return statistics.median(p[2] for p in main.pts)
