"""Handlers: render_clip, export."""
from __future__ import annotations

import csv
import io
import shutil
import zipfile
from pathlib import Path

from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal
from ..models import Asset, Campaign, Clip, Export, SourceVideo
from ..services import cover as cover_mod, media, naming, qc as qc_mod, renderer_hash, subtitles
from ..services.clips import effective_caption_words
from ..services.compliance import check_clip
from ..services.render import engine
from ..storage import get_storage
from ..utils import clip_filename
from .queue import JobContext, queue

S = get_settings()


def resolve_assets(db, settings: dict) -> tuple[Path | None, Path | None]:
    """Paths of the logo / music files a clip's settings ask for. Fails clearly if an asset was deleted."""
    storage = get_storage()
    out: list[Path | None] = []
    for kind, cfg in (("logo", (settings.get("branding") or {}).get("logo") or {}), ("music", settings.get("music") or {})):
        if not cfg.get("enabled"):
            out.append(None)
            continue
        aid = cfg.get("asset_id")
        a = db.get(Asset, aid) if aid else None
        if not a or not storage.exists(a.storage_key):
            raise RuntimeError(f"The {kind} file selected for this clip is missing{'' if aid else ' (none chosen)'}. "
                               f"Upload it again or switch the {kind} off in the clip's settings.")
        out.append(storage.local_path(a.storage_key))
    return out[0], out[1]


def render_clip(ctx: JobContext) -> dict:
    clip_id, force = ctx.payload["clip_id"], ctx.payload.get("force", False)
    storage = get_storage()
    with SessionLocal() as db:
        clip = db.get(Clip, clip_id)
        if not clip:
            raise RuntimeError("Clip no longer exists")
        video = db.get(SourceVideo, clip.video_id)
        if not video or not video.storage_key or video.import_status != "done":
            raise RuntimeError("The source video is not ready (import failed or still running).")
        h = renderer_hash.clip_hash(db, clip)
        if not force and clip.status in ("ready", "queued") and clip.render_hash == h and clip.output_key and storage.exists(clip.output_key):
            clip.status = "ready"
            db.commit()
            ctx.log("inputs unchanged since the last render — skipping")
            return {"skipped": True}
        clip.status = "rendering"
        db.commit()
        words = effective_caption_words(db, clip)
        source = storage.local_path(video.storage_key)
        face_src = storage.local_path(video.proxy_key) if video.proxy_key and storage.exists(video.proxy_key) else source
        start, end, settings, title = clip.start, clip.end, clip.settings, clip.title
        src_info = {"width": video.width, "height": video.height, "has_audio": video.has_audio}
        logo_path, music_path = resolve_assets(db, settings)
        if end > (video.duration or end):
            end = video.duration
    out_key = f"clips/{clip_id}/clip.mp4"
    out = storage.new_path(out_key)
    res = engine.render(ctx, clip_id=clip_id, source=source, face_source=face_src, start=start, end=end, settings=settings,
                        words_abs=words, title_fallback=title, out_path=out, src_info=src_info,
                        logo_path=logo_path, music_path=music_path)
    ctx.progress(0.96, "Quality check", force=True)
    info = media.probe(out)
    audio_cfg = settings.get("audio", {})
    try:
        report = qc_mod.analyze(out, expect_audio=bool(src_info["has_audio"]), expected_duration=res["out_len"],
                                target_lufs=float(audio_cfg.get("target_lufs", -16)) if audio_cfg.get("normalize", True) else None,
                                loudness_tolerance=4.0 if (settings.get("music") or {}).get("enabled") else 2.5)
    except Exception as e:  # noqa: BLE001  (a failed check must never fail a good render)
        ctx.log(f"quality check could not run: {e}")
        report = {"version": qc_mod.QC_VERSION, "error": str(e)[:300], "ok": True, "errors": 0, "warnings": 0, "issues": [], "metrics": {}}
    ctx.progress(0.98, "Finalising", force=True)
    thumb_key = f"clips/{clip_id}/thumb.jpg"
    media.make_thumbnail(out, storage.new_path(thumb_key), at=min(1.0, info["duration"] / 2), width=360)
    with SessionLocal() as db:
        clip = db.get(Clip, clip_id)
        clip.status, clip.error = "ready", None
        clip.output_key, clip.thumbnail_key = out_key, thumb_key
        clip.out_duration, clip.out_width, clip.out_height, clip.out_size = info["duration"], info["width"], info["height"], info["size"]
        clip.render_hash = h
        clip.qc = report
        clip.export_status = "none"
        db.commit()
    if report.get("errors"):
        ctx.log("quality check ERRORS: " + "; ".join(f"{i['label']}: {i['detail']}" for i in report["issues"] if i["severity"] == "error"))
    return {"duration": info["duration"], "notes": res["notes"], "qc_errors": report.get("errors", 0), "qc_warnings": report.get("warnings", 0)}


def render_failed(db, job, error: str) -> None:
    c = db.get(Clip, job.payload.get("clip_id"))
    if c:
        c.status = "cancelled" if error == "cancelled" else "failed"
        c.error = None if error == "cancelled" else error[:1500]


# ---------------------------------------------------------------------- export
def _same_encode(settings: dict, clip: Clip) -> bool:
    enc = clip.settings.get("encode", {})
    ow, oh = media.output_size(clip.settings.get("aspect", "9:16"), int(settings.get("resolution") or enc.get("resolution", 1080)))
    return (
        (not settings.get("resolution") or (ow == clip.out_width and oh == clip.out_height))
        and (not settings.get("fps") or settings["fps"] == enc.get("fps"))
        and (not settings.get("codec") or settings["codec"] == enc.get("codec", "h264"))
        and (settings.get("crf") is None or settings["crf"] == enc.get("crf"))
        and (not settings.get("audio_bitrate") or settings["audio_bitrate"] == enc.get("audio_bitrate", "192k"))
    )


def _sidecars(r: dict, video: Path, tmp: Path, include: set[str], files: list, notes: list) -> None:
    """Write the requested companion files for one exported clip next to it in the archive."""
    stem = Path(r["name"]).stem
    if "srt" in include and r["cues"]:
        p = tmp / f"{stem}.srt"
        p.write_text(subtitles.to_srt(r["cues"]), encoding="utf-8")
        files.append((p, p.name))
    if "vtt" in include and r["cues"]:
        p = tmp / f"{stem}.vtt"
        p.write_text(subtitles.to_vtt(r["cues"]), encoding="utf-8")
        files.append((p, p.name))
    if "cover" in include:
        try:
            dur = r["dur"] or media.probe(video)["duration"]
            t = r["cover_time"] if r["cover_time"] is not None else cover_mod.pick_cover_time(video, dur)
            p = cover_mod.extract_cover(video, min(t, max(0.0, dur - 0.05)), tmp / f"{stem}.jpg")
            files.append((p, p.name))
        except Exception as e:  # noqa: BLE001
            notes.append(f"{r['name']}: cover image failed ({e})")
    if "post_text" in include and (r["post"] or "").strip():
        p = tmp / f"{stem}.txt"
        p.write_text(r["post"].strip() + "\n", encoding="utf-8")
        files.append((p, p.name))


def export(ctx: JobContext) -> dict:
    export_id = ctx.payload["export_id"]
    xs = ctx.payload.get("settings", {})
    template = ctx.payload.get("template") or naming.DEFAULT_TEMPLATE
    include = set(ctx.payload.get("include") or [])
    allow_non = ctx.payload.get("allow_noncompliant", True)
    storage = get_storage()
    with SessionLocal() as db:
        ex = db.get(Export, export_id)
        ex.status = "running"
        db.commit()
        clips = [db.get(Clip, i) for i in ex.clip_ids]
        clips = [c for c in clips if c]
        camp = db.get(Campaign, ex.campaign_id) if ex.campaign_id else None
        rows, skipped, notes = [], [], []
        used_names: set[str] = set()
        for c in clips:
            cp = db.get(Campaign, c.campaign_id)
            if c.status != "ready" or not c.output_key or not storage.exists(c.output_key):
                skipped.append((c.id, "not rendered"))
                continue
            comp = check_clip(db, cp, c)
            if not allow_non and comp["status"] != "pass":
                skipped.append((c.id, f"compliance: {comp['status']}"))
                continue
            stem = naming.render_stem(template, {"campaign": cp.name, "creator": cp.creator, "title": c.title, "source": c.video.filename,
                                                 "n": c.number, "id": c.id, "score": c.score, "duration": c.out_duration})
            name = naming.unique_name(stem, "mp4", used_names)
            cues = []
            if include & {"srt", "vtt"}:
                cues = subtitles.build_cues(subtitles.output_words(db, c, c.video.duration))
                if not cues:
                    notes.append(f"{name}: no caption words, subtitle files skipped")
            qc_c = c.qc or {}
            rows.append({"id": c.id, "number": c.number, "name": name, "key": c.output_key, "cues": cues, "cover_time": c.cover_time,
                         "qc": ("error" if qc_c.get("errors") else "warn" if qc_c.get("warnings") else "ok") if qc_c and not qc_c.get("error") else "not checked",
                         "title": c.title, "score": c.score, "dur": c.out_duration, "source": c.video.filename, "post": c.post_text,
                         "compliance": comp["status"], "enc": dict(c.settings.get("encode", {})), "aspect": c.settings.get("aspect", "9:16"),
                         "same": _same_encode(xs, c), "w": c.out_width, "h": c.out_height, "has_audio": c.video.has_audio,
                         "camp": cp.name, "creator": cp.creator})
    if not rows:
        raise RuntimeError("Nothing to export: " + ("; ".join(f"clip {i}: {r}" for i, r in skipped) or "no clips selected."))
    rows.sort(key=lambda r: (r["camp"], r["number"]))
    tmp = S.tmp_dir / f"export{export_id}"
    tmp.mkdir(parents=True, exist_ok=True)
    files: list[tuple[Path, str]] = []
    try:
        for i, r in enumerate(rows):
            ctx.progress(i / len(rows), f"Preparing {r['name']}")
            src = storage.local_path(r["key"])
            if r["same"]:
                files.append((src, r["name"]))  # no unnecessary re-encode
                _sidecars(r, src, tmp, include, files, notes)
                continue
            enc = {**r["enc"], **{k: v for k, v in xs.items() if v}}
            if xs.get("crf") is not None:
                enc["crf"] = xs["crf"]
            res = int(xs.get("resolution") or r["enc"].get("resolution", 1080))
            ow, oh = media.output_size(r["aspect"], res)
            dst = tmp / r["name"]
            fps = f",fps={xs['fps']}" if xs.get("fps") else ""
            args = ["-i", str(src), "-vf", f"scale={ow}:{oh}:flags=lanczos{fps},setsar=1", *engine.encode_args(enc, None, r["has_audio"]),
                    "-map", "0:v:0", *(["-map", "0:a:0"] if r["has_audio"] else []), str(dst)]
            media.run_ffmpeg(args, ctx=ctx, duration=r["dur"], progress_base=i / len(rows), progress_span=0.9 / len(rows), label=f"Encoding {r['name']}")
            files.append((dst, r["name"]))
            _sidecars(r, dst, tmp, include, files, notes)
        ctx.progress(0.92, "Writing archive", force=True)
        with SessionLocal() as db:
            ex = db.get(Export, export_id)
            single = len(files) == 1 and not include
            stem = (camp.name if camp else "clips")
            from ..utils import slugify

            fname = files[0][1] if single else f"{slugify(stem, 'clips')}_{slugify(camp.creator, '') + '_' if camp and camp.creator else ''}export_{export_id}.zip"
            base_of = {r["name"]: Path(r["name"]).stem for r in rows}
            key = f"exports/{export_id}/{fname}"
            dest = storage.new_path(key)
            if single:
                shutil.copyfile(files[0][0], dest)
            else:
                manifest = io.StringIO()
                w = csv.writer(manifest)
                w.writerow(["filename", "title", "score", "duration_s", "source_video", "compliance_status", "quality_check", "post_text",
                            "subtitles", "cover"])
                names_in_zip = {n for _, n in files}
                for r in rows:
                    stem_r = base_of[r["name"]]
                    subs = ";".join(n for n in (f"{stem_r}.srt", f"{stem_r}.vtt") if n in names_in_zip)
                    cov = f"{stem_r}.jpg" if f"{stem_r}.jpg" in names_in_zip else ""
                    w.writerow([r["name"], r["title"], r["score"], round(r["dur"] or 0, 2), r["source"], r["compliance"], r["qc"],
                                r["post"].replace("\n", " "), subs, cov])
                with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
                    for path, name in files:
                        z.write(path, arcname=name)
                    z.writestr("manifest.csv", manifest.getvalue())
            ex.kind, ex.filename, ex.storage_key, ex.size_bytes, ex.status, ex.error = ("file" if single else "zip"), fname, key, dest.stat().st_size, "ready", None
            ex.clip_ids = [r["id"] for r in rows]
            for r in rows:
                c = db.get(Clip, r["id"])
                if c:
                    c.export_status = "exported"
            db.commit()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"files": len(rows), "skipped": skipped, "notes": notes}


def export_failed(db, job, error: str) -> None:
    ex = db.get(Export, job.payload.get("export_id"))
    if ex:
        ex.status = "failed"
        ex.error = "Cancelled" if error == "cancelled" else error[:1500]


def register() -> None:
    queue.register("render_clip", render_clip, render_failed)
    queue.register("export", export, export_failed)
