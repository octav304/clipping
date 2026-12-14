"""Handlers: ingest (probe + thumbnail), proxy (browser-playable preview), import_url."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse, unquote

import httpx

from ..config import get_settings
from ..db import SessionLocal
from ..models import SourceVideo
from ..services import media
from ..storage import get_storage
from .queue import Cancelled, JobContext, queue

S = get_settings()
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi", ".mpg", ".mpeg", ".ts", ".mts"}


def _set_video(video_id: int, **fields) -> None:
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        if v:
            for k, val in fields.items():
                setattr(v, k, val)
            db.commit()


def ingest(ctx: JobContext) -> dict:
    video_id = ctx.payload["video_id"]
    storage = get_storage()
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        if not v or not v.storage_key:
            raise RuntimeError("Source video record or file is missing")
        key = v.storage_key
    _set_video(video_id, import_status="running", error=None)
    ctx.progress(0.1, "Reading metadata")
    path = storage.local_path(key)
    info = media.probe(path)
    ctx.log(f"probe: {info['width']}x{info['height']} {info['fps']}fps {info['duration']:.1f}s audio={info['has_audio']}")
    if info["duration"] <= 0:
        raise media.MediaError("Video has no readable duration.")
    ctx.progress(0.5, "Creating thumbnail")
    thumb_key = f"sources/{video_id}/thumb.jpg"
    media.make_thumbnail(path, storage.new_path(thumb_key), at=min(max(info["duration"] * 0.08, 0.5), 30))
    _set_video(video_id, duration=info["duration"], width=info["width"], height=info["height"], fps=info["fps"],
               size_bytes=info["size"], has_audio=info["has_audio"], thumbnail_key=thumb_key, import_status="done")
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        v.proxy_status = "queued"
        db.commit()
        queue.enqueue(db, "proxy", {"video_id": video_id}, campaign_id=v.campaign_id, ref_type="video", ref_id=video_id,
                      label=f"Preview proxy · {v.filename}", priority=1)
    return {"duration": info["duration"]}


def ingest_failed(db, job, error: str) -> None:
    v = db.get(SourceVideo, job.payload.get("video_id"))
    if v and v.import_status != "done":
        v.import_status = "failed"
        v.error = error if error != "cancelled" else "Import cancelled"


def proxy(ctx: JobContext) -> dict:
    video_id = ctx.payload["video_id"]
    storage = get_storage()
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        if not v:
            raise RuntimeError("Video no longer exists")
        key, ext, w, h, fps, dur = v.storage_key, Path(v.storage_key).suffix.lower(), v.width or 0, v.height or 0, v.fps or 30, v.duration or 0
    info = media.probe(storage.local_path(key))
    _set_video(video_id, proxy_status="running")
    # No unnecessary reprocessing: small H.264/AAC MP4s already play in browsers.
    if ext in (".mp4", ".m4v") and info["vcodec"] == "h264" and info["acodec"] in (None, "aac") and min(w, h) <= 720:
        _set_video(video_id, proxy_key=key, proxy_status="done")
        ctx.log("original is already a small browser-friendly H.264/AAC file; reusing it as proxy")
        return {"reused_original": True}
    out_key = f"sources/{video_id}/proxy.mp4"
    out = storage.new_path(out_key)
    tmp = out.with_suffix(".tmp.mp4")
    vf = "scale='if(gt(iw,ih),-2,480)':'if(gt(iw,ih),480,-2)'"
    args = ["-i", str(storage.local_path(key)), "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf]
    if fps > 30.5:
        args += ["-r", "30"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
             "-movflags", "+faststart", str(tmp)]
    try:
        media.run_ffmpeg(args, ctx=ctx, duration=dur, label="Building preview proxy")
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    _set_video(video_id, proxy_key=out_key, proxy_status="done")
    return {}


def proxy_failed(db, job, error: str) -> None:
    v = db.get(SourceVideo, job.payload.get("video_id"))
    if v:
        v.proxy_status = "failed"


# ------------------------------------------------------------------- URL import
def _filename_from_response(url: str, resp: httpx.Response) -> str:
    cd = resp.headers.get("content-disposition", "")
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", cd, re.I)
    name = unquote(m.group(1)) if m else unquote(Path(urlparse(url).path).name)
    return name or "video"


def import_url(ctx: JobContext) -> dict:
    video_id, url = ctx.payload["video_id"], ctx.payload["url"]
    storage = get_storage()
    scheme = urlparse(url).scheme.lower()
    if scheme not in ("http", "https"):
        raise RuntimeError("Only http(s) URLs are supported.")
    _set_video(video_id, import_status="running", error=None)
    key_base = f"sources/{video_id}"

    direct_ok = False
    resp_name = None
    try:
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30, read=60)) as client:
            with client.stream("GET", url) as r:
                if r.status_code >= 400:
                    raise RuntimeError(f"The server answered HTTP {r.status_code} for this URL.")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                resp_name = _filename_from_response(str(r.url), r)
                ext = Path(resp_name).suffix.lower()
                if ctype.startswith("video/") or (ctype in ("application/octet-stream", "binary/octet-stream") and ext in VIDEO_EXTS) or ext in VIDEO_EXTS and not ctype.startswith("text/"):
                    direct_ok = True
                    ext = ext if ext in VIDEO_EXTS else ".mp4"
                    key = f"{key_base}/original{ext}"
                    dest = storage.new_path(key)
                    tmp = dest.with_suffix(dest.suffix + ".part")
                    total = int(r.headers.get("content-length") or 0)
                    done = 0
                    ctx.log(f"direct download: {ctype} {total or '?'} bytes")
                    with open(tmp, "wb") as f:
                        for chunk in r.iter_bytes(1024 * 1024):
                            f.write(chunk)
                            done += len(chunk)
                            if total:
                                ctx.progress(0.9 * done / total, f"Downloading {done // (1024 * 1024)} MB")
                            else:
                                ctx.check_cancel()
                    tmp.replace(dest)
                    _set_video(video_id, storage_key=key, filename=resp_name if Path(resp_name).suffix else resp_name + ext, size_bytes=done)
    except httpx.HTTPError as e:
        raise RuntimeError(f"Could not reach the URL: {e}") from e

    if not direct_ok:
        if shutil.which(S.ytdlp_bin) is None:
            raise RuntimeError(
                "This URL is a web page, not a direct video file, and yt-dlp is not installed. "
                "Install yt-dlp (pip install yt-dlp) for supported sites, or download the video yourself and upload it."
            )
        out_tpl = str(storage.new_path(f"{key_base}/original.%(ext)s"))
        cmd = [S.ytdlp_bin, "--no-playlist", "--newline", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
               "--merge-output-format", "mp4", "-o", out_tpl, "--progress-template", "download:%(progress._percent_str)s", url]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        ctx.register_process(proc)
        tail: list[str] = []
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                line = line.strip()
                tail = (tail + [line])[-12:]
                m = re.match(r"download:\s*([\d.]+)%", line)
                if m:
                    ctx.progress(0.9 * float(m.group(1)) / 100, "Downloading (yt-dlp)")
            rc = proc.wait()
        finally:
            ctx.unregister_process(proc)
        if ctx.is_cancelled():
            raise Cancelled()
        if rc != 0:
            raise RuntimeError("yt-dlp could not download this URL: " + " | ".join(tail[-4:]))
        files = sorted(Path(storage.local_path(key_base)).glob("original.*"))
        files = [f for f in files if f.suffix.lower() in VIDEO_EXTS]
        if not files:
            raise RuntimeError("yt-dlp finished but produced no video file.")
        f = files[0]
        _set_video(video_id, storage_key=f"{key_base}/{f.name}", filename=f.name, size_bytes=f.stat().st_size)

    ctx.progress(0.95, "Download complete, analysing file", force=True)
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        queue.enqueue(db, "ingest", {"video_id": video_id}, campaign_id=v.campaign_id, ref_type="video", ref_id=video_id,
                      label=f"Import · {v.filename}", priority=2)
    return {}


def import_url_failed(db, job, error: str) -> None:
    v = db.get(SourceVideo, job.payload.get("video_id"))
    if v:
        v.import_status = "failed"
        v.error = error if error != "cancelled" else "Import cancelled"


def register() -> None:
    queue.register("ingest", ingest, ingest_failed)
    queue.register("proxy", proxy, proxy_failed)
    queue.register("import_url", import_url, import_url_failed)
