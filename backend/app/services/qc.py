"""Automatic technical checks of a *rendered* clip (real measurements via FFmpeg, nothing estimated).

One decoding pass measures: integrated loudness + true peak (EBU R128), black frames, frozen video and silence.
Findings have a severity: `error` (the clip is probably unusable: no audio, wrong length, long black screen)
or `warn` (worth a look: off-target loudness, clipping, long silence, frozen picture).
Errors feed the compliance checker; warnings are only shown.
"""
from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import get_settings
from . import media

S = get_settings()
QC_VERSION = 1

_RE_BLACK = re.compile(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)")
_RE_FREEZE_D = re.compile(r"lavfi\.freeze_duration:\s*([\d.]+)")
_RE_SIL_D = re.compile(r"silence_duration:\s*([\d.]+)")
_RE_SIL_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_RE_I = re.compile(r"^\s*I:\s+(-?[\d.]+|-inf)\s+LUFS", re.M)
_RE_LRA = re.compile(r"^\s*LRA:\s+(-?[\d.]+)\s+LU", re.M)
_RE_PEAK = re.compile(r"^\s*Peak:\s+(-?[\d.]+|-inf)\s+dBFS", re.M)


def parse_ffmpeg_report(text: str, duration: float) -> dict[str, Any]:
    """Pure function: FFmpeg stderr → metrics. (Unit-tested with captured real output.)"""
    black = [float(m.group(3)) for m in _RE_BLACK.finditer(text)]
    freeze = [float(m.group(1)) for m in _RE_FREEZE_D.finditer(text)]
    sil = [float(m.group(1)) for m in _RE_SIL_D.finditer(text)]
    # silence that runs to the end of the clip has a start but no duration line
    starts = [float(m.group(1)) for m in _RE_SIL_START.finditer(text)]
    if len(starts) > len(sil) and duration:
        sil.append(max(0.0, duration - max(0.0, starts[-1])))

    def last_num(rx: re.Pattern[str]) -> float | None:
        ms = rx.findall(text)
        if not ms:
            return None
        v = ms[-1]
        return None if v == "-inf" else float(v)

    return {
        "lufs": last_num(_RE_I), "lra": last_num(_RE_LRA), "true_peak": last_num(_RE_PEAK),
        "black_total": round(sum(black), 2), "black_longest": round(max(black, default=0.0), 2),
        "freeze_longest": round(max(freeze, default=0.0), 2),
        "silence_total": round(sum(sil), 2), "silence_longest": round(max(sil, default=0.0), 2),
        "silence_ratio": round(min(1.0, sum(sil) / duration), 3) if duration else 0.0,
    }


def evaluate(metrics: dict[str, Any], *, duration: float, expected_duration: float | None, expect_audio: bool, has_audio: bool,
             target_lufs: float | None, loudness_tolerance: float = 2.5, audio_duration: float | None = None,
             video_duration: float | None = None) -> list[dict[str, str]]:
    """Pure function: metrics → findings."""
    issues: list[dict[str, str]] = []

    def add(cid: str, sev: str, label: str, detail: str) -> None:
        issues.append({"id": cid, "severity": sev, "label": label, "detail": detail})

    if expected_duration is not None:
        diff = abs(duration - expected_duration)
        if diff > 0.5:
            add("length", "error", "Rendered length", f"{duration:.1f}s, expected {expected_duration:.1f}s.")
        else:
            add("length", "ok", "Rendered length", f"{duration:.1f}s")
    if expect_audio and not has_audio:
        add("audio", "error", "Audio track", "The source has audio but the rendered clip has none.")
    elif has_audio and audio_duration is not None and video_duration is not None and audio_duration < video_duration - 0.5:
        add("audio", "error", "Audio track", f"The audio ends after {audio_duration:.1f}s but the video runs {video_duration:.1f}s.")
    elif has_audio:
        add("audio", "ok", "Audio track", "Present")
        lufs, tp = metrics.get("lufs"), metrics.get("true_peak")
        if lufs is None:
            add("loudness", "warn", "Loudness", "No measurable audio — the clip may be silent.")
        elif target_lufs is not None and abs(lufs - target_lufs) > loudness_tolerance:
            add("loudness", "warn", "Loudness", f"{lufs:.1f} LUFS (target {target_lufs:g} ±{loudness_tolerance:g}).")
        else:
            add("loudness", "ok", "Loudness", f"{lufs:.1f} LUFS")
        if tp is not None and tp > -0.5:
            add("peak", "warn", "True peak", f"{tp:.1f} dBTP — may clip after platform re-encoding.")
        if metrics.get("silence_longest", 0) >= 3.0 or metrics.get("silence_ratio", 0) > 0.4:
            add("silence", "warn", "Silence", f"{metrics['silence_total']:.1f}s silent in total, longest {metrics['silence_longest']:.1f}s.")
    if metrics.get("black_longest", 0) >= 1.0:
        add("black", "error", "Black frames", f"A black screen lasts {metrics['black_longest']:.1f}s.")
    elif metrics.get("black_longest", 0) >= 0.4:
        add("black", "warn", "Black frames", f"A black screen lasts {metrics['black_longest']:.1f}s.")
    if metrics.get("freeze_longest", 0) >= 2.0:
        add("freeze", "warn", "Frozen picture", f"The picture is frozen for {metrics['freeze_longest']:.1f}s (still image or stuck source?).")
    return issues


def measure_lufs(path: Path, start: float = 0.0, length: float | None = None) -> float | None:
    """Integrated loudness of a stretch of a file (None if it has no measurable audio)."""
    cmd = [S.ffmpeg_bin, "-hide_banner", "-nostdin", "-nostats", "-ss", f"{start:.3f}"]
    if length:
        cmd += ["-t", f"{length:.3f}"]
    cmd += ["-i", str(path), "-vn", "-af", "ebur128=framelog=quiet", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise media.MediaError(f"Loudness measurement failed: {r.stderr.strip()[-200:]}")
    ms = _RE_I.findall(r.stderr)
    return None if not ms or ms[-1] == "-inf" else float(ms[-1])


def stream_durations(path: Path) -> dict[str, float]:
    """End time of the last packet of each stream. Format-independent (Matroska stores no per-stream duration) and it
    exposes an audio track that ends before the video, which the container duration hides."""
    out: dict[str, float] = {}
    for kind, sel in (("video", "v:0"), ("audio", "a:0")):
        r = subprocess.run([S.ffprobe_bin, "-v", "error", "-select_streams", sel, "-show_entries", "packet=pts_time,duration_time",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=120)
        end = None
        for line in r.stdout.splitlines():
            parts = line.strip().strip(",").split(",")
            try:
                pts = float(parts[0])
                dur = float(parts[1]) if len(parts) > 1 and parts[1] not in ("", "N/A") else 0.0
            except (ValueError, IndexError):
                continue
            end = max(end or 0.0, pts + dur)
        if end is not None:
            out[kind] = end
    return out


def analyze(path: Path, *, expect_audio: bool, expected_duration: float | None, target_lufs: float | None,
            loudness_tolerance: float = 2.5) -> dict[str, Any]:
    info = media.probe(path)
    dur = info["duration"]
    vf = "blackdetect=d=0.4:pix_th=0.10,freezedetect=n=-60dB:d=2"
    cmd = [S.ffmpeg_bin, "-hide_banner", "-nostdin", "-nostats", "-i", str(path), "-vf", vf]
    if info["has_audio"]:
        cmd += ["-af", "ebur128=peak=true:framelog=quiet,silencedetect=n=-45dB:d=1.5"]
    cmd += ["-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=max(120, dur * 6))
    except FileNotFoundError:
        raise media.MediaError("ffmpeg not found.")
    if r.returncode != 0:
        raise media.MediaError(f"Quality check failed: {r.stderr.strip()[-300:]}")
    metrics = parse_ffmpeg_report(r.stderr, dur)
    sd = stream_durations(path)
    issues = evaluate(metrics, duration=dur, expected_duration=expected_duration, expect_audio=expect_audio,
                      has_audio=info["has_audio"], target_lufs=target_lufs, loudness_tolerance=loudness_tolerance,
                      audio_duration=sd.get("audio"), video_duration=sd.get("video"))
    return {
        "version": QC_VERSION, "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ok": not any(i["severity"] == "error" for i in issues),
        "errors": sum(i["severity"] == "error" for i in issues), "warnings": sum(i["severity"] == "warn" for i in issues),
        "issues": issues, "metrics": metrics, "duration": round(dur, 2),
    }
