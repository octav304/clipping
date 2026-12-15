"""FFmpeg / ffprobe helpers. All real work: no placeholders."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from ..config import get_settings
from ..jobs.queue import Cancelled, JobContext

S = get_settings()


class MediaError(RuntimeError):
    pass


def ffmpeg_available() -> dict:
    out = {}
    for name, binary in (("ffmpeg", S.ffmpeg_bin), ("ffprobe", S.ffprobe_bin)):
        out[name] = shutil.which(binary) is not None
    return out


def probe(path: Path) -> dict:
    """Return duration/size/fps/audio info. Raises MediaError with a readable message on failure."""
    if not Path(path).exists():
        raise MediaError(f"File not found: {path}")
    try:
        r = subprocess.run(
            [S.ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120,
        )
    except FileNotFoundError:
        raise MediaError("ffprobe not found. Install FFmpeg and make sure it is on PATH (or set CLIPFACTORY_FFPROBE_BIN).")
    if r.returncode != 0:
        raise MediaError(f"ffprobe could not read this file (corrupt or unsupported?): {r.stderr.strip()[-400:]}")
    info = json.loads(r.stdout or "{}")
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v:
        raise MediaError("No video stream found in this file.")
    fmt = info.get("format", {})
    duration = float(fmt.get("duration") or v.get("duration") or 0)
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int((v.get("tags") or {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    fps = 0.0
    rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
    try:
        n, d = rate.split("/")
        fps = float(n) / float(d) if float(d) else 0.0
    except Exception:
        pass
    return {
        "duration": duration, "width": w, "height": h, "fps": round(fps, 3) or 30.0,
        "has_audio": a is not None, "size": int(fmt.get("size") or Path(path).stat().st_size),
        "vcodec": v.get("codec_name"), "acodec": a.get("codec_name") if a else None,
        "audio_sample_rate": int(a.get("sample_rate", 0)) if a else 0,
    }


def _ffprobe_json(path: Path) -> dict:
    try:
        r = subprocess.run([S.ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                           capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        raise MediaError("ffprobe not found. Install FFmpeg and make sure it is on PATH (or set CLIPFACTORY_FFPROBE_BIN).")
    if r.returncode != 0:
        raise MediaError(f"This file could not be read (corrupt or unsupported?): {r.stderr.strip()[-300:]}")
    return json.loads(r.stdout or "{}")


def probe_image(path: Path) -> dict:
    info = _ffprobe_json(path)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v or not v.get("width"):
        raise MediaError("This is not an image file.")
    return {"width": int(v["width"]), "height": int(v["height"])}


def probe_audio(path: Path) -> dict:
    info = _ffprobe_json(path)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not a:
        raise MediaError("No audio stream found in this file.")
    dur = float(info.get("format", {}).get("duration") or a.get("duration") or 0)
    if dur < 1.0:
        raise MediaError("The audio is shorter than one second.")
    return {"duration": dur}


def _time_to_sec(s: str) -> float:
    try:
        h, m, sec = s.split(":")
        return int(h) * 3600 + int(m) * 60 + float(sec)
    except Exception:
        return 0.0


_FFMPEG_MAJOR: int | None = None


def ffmpeg_major() -> int | None:
    """Major version of the configured FFmpeg (None when it cannot be told, e.g. a git-master build). Cached."""
    global _FFMPEG_MAJOR
    if _FFMPEG_MAJOR is None:
        try:
            out = subprocess.run([S.ffmpeg_bin, "-version"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        m = re.search(r"ffmpeg version n?(\d+)\.", out)
        _FFMPEG_MAJOR = int(m.group(1)) if m else 0     # 0 = unknown
    return _FFMPEG_MAJOR or None


_DETECT = object()


def filter_complex_file_args(path: str, major: object = _DETECT) -> list[str]:
    """Read the filtergraph from a file. FFmpeg 7 added `-/filter_complex FILE` and removed `-filter_complex_script` in later releases;
    FFmpeg 6 and older only know the old option. Unknown versions (git builds) are treated as new."""
    if major is _DETECT:
        major = ffmpeg_major()          # None when the version cannot be told
    return ["-filter_complex_script", path] if isinstance(major, int) and major < 7 else ["-/filter_complex", path]


def run_ffmpeg(args: list[str], *, ctx: JobContext | None = None, duration: float | None = None,
               progress_base: float = 0.0, progress_span: float = 1.0, label: str = "", cwd: Path | None = None) -> None:
    """Run FFmpeg, parse its `-progress` stream for *real* progress, support cancellation.

    `args` excludes the binary and global flags. Raises MediaError (with stderr tail) on failure.
    """
    cmd = [S.ffmpeg_bin, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]
    if S.ffmpeg_threads:
        cmd += ["-threads", str(S.ffmpeg_threads)]
    cmd += args
    err = tempfile.TemporaryFile(mode="w+")
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1, cwd=str(cwd) if cwd else None)
    except FileNotFoundError:
        raise MediaError("ffmpeg not found. Install FFmpeg and make sure it is on PATH (or set CLIPFACTORY_FFMPEG_BIN).")
    if ctx:
        ctx.register_process(proc)
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time=") and duration and ctx:
                t = _time_to_sec(line.split("=", 1)[1])
                frac = min(1.0, t / duration) if duration > 0 else 0.0
                ctx.progress(progress_base + progress_span * frac, label or None)
        rc = proc.wait()
    except Cancelled:
        _terminate(proc)
        raise
    finally:
        if ctx:
            ctx.unregister_process(proc)
    if ctx and ctx.is_cancelled():
        raise Cancelled()
    if rc != 0:
        err.seek(0)
        tail = err.read()[-1500:]
        raise MediaError(f"ffmpeg failed (exit {rc}): {tail.strip()}")
    err.close()


def _terminate(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        proc.kill()


def make_thumbnail(src: Path, out: Path, at: float, width: int = 480) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [S.ffmpeg_bin, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{max(0.0, at):.3f}", "-i", str(src),
           "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not out.exists():
        raise MediaError(f"Could not create thumbnail: {r.stderr.strip()[-300:]}")


def extract_audio_wav(src: Path, out: Path, ctx: JobContext | None = None, duration: float | None = None) -> None:
    """16 kHz mono PCM, the format speech models want."""
    out.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out)],
               ctx=ctx, duration=duration, label="Extracting audio")


def parse_aspect(aspect: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", aspect or "")
    if not m:
        raise ValueError(f"Invalid aspect ratio: {aspect!r}")
    return int(m.group(1)), int(m.group(2))


def output_size(aspect: str, short_side: int = 1080) -> tuple[int, int]:
    """Output (width, height), both even. `short_side` is the smaller dimension."""
    aw, ah = parse_aspect(aspect)
    if aw <= ah:
        w, h = short_side, short_side * ah / aw
    else:
        h, w = short_side, short_side * aw / ah
    return int(round(w / 2) * 2), int(round(h / 2) * 2)
