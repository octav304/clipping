from __future__ import annotations

import os
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m, schemas
from ..config import get_settings
from ..db import get_db
from ..jobs.handlers_media import VIDEO_EXTS
from ..jobs.queue import queue
from ..serializers import video_out
from ..storage import get_storage
from .campaigns import get_campaign

router = APIRouter(tags=["videos"])
S = get_settings()


def get_video(db: Session, vid: int) -> m.SourceVideo:
    v = db.get(m.SourceVideo, vid)
    if not v:
        raise HTTPException(404, "Video not found")
    return v


def _new_video(db: Session, campaign_id: int, filename: str, origin: str, url: str | None = None, confirmed: bool = False) -> m.SourceVideo:
    v = m.SourceVideo(campaign_id=campaign_id, filename=filename, origin=origin, origin_url=url, source_confirmed=confirmed)
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


@router.post("/api/campaigns/{cid}/videos", response_model=schemas.VideoOut, status_code=201)
def upload_video(cid: int, file: UploadFile = File(...), source_confirmed: bool = False, db: Session = Depends(get_db)):
    """Upload one video (the UI sends several files as parallel requests). Streams to disk."""
    get_campaign(db, cid)
    name = os.path.basename(file.filename or "video")
    ext = Path(name).suffix.lower()
    if ext not in VIDEO_EXTS:
        raise HTTPException(415, f"Unsupported file type '{ext or name}'. Supported: {', '.join(sorted(VIDEO_EXTS))}")
    v = _new_video(db, cid, name, "upload", confirmed=source_confirmed)
    key = f"sources/{v.id}/original{ext}"
    try:
        size = get_storage().save_stream(key, file.file)
    except Exception as e:  # noqa: BLE001
        db.delete(v)
        db.commit()
        get_storage().delete_prefix(f"sources/{v.id}")
        raise HTTPException(500, f"Could not store the upload: {e}")
    if size == 0:
        db.delete(v)
        db.commit()
        raise HTTPException(400, "The uploaded file is empty.")
    v.storage_key, v.size_bytes = key, size
    db.commit()
    queue.enqueue(db, "ingest", {"video_id": v.id}, campaign_id=cid, ref_type="video", ref_id=v.id, label=f"Import · {name}", priority=2)
    return video_out(db, v)


@router.post("/api/campaigns/{cid}/videos/import-path", response_model=schemas.VideoOut, status_code=201)
def import_path(cid: int, body: schemas.ImportPathIn, db: Session = Depends(get_db)):
    """Import a large file that already sits on the machine running Clip Factory (no upload needed)."""
    get_campaign(db, cid)
    src = Path(body.path).expanduser()
    if not src.is_file():
        raise HTTPException(404, f"No such file on the server machine: {src}")
    if src.suffix.lower() not in VIDEO_EXTS:
        raise HTTPException(415, f"Unsupported file type '{src.suffix}'.")
    roots = [Path(r).expanduser().resolve() for r in S.local_import_roots.split(",") if r.strip()]
    if roots and not any(r in src.resolve().parents for r in roots):
        raise HTTPException(403, "This path is outside the allowed import folders (CLIPFACTORY_LOCAL_IMPORT_ROOTS).")
    v = _new_video(db, cid, src.name, "path", str(src), body.source_confirmed)
    key = f"sources/{v.id}/original{src.suffix.lower()}"
    dest = get_storage().new_path(key)
    try:
        os.link(src, dest)  # instant, no extra disk space when on the same volume
    except OSError:
        shutil.copyfile(src, dest)
    v.storage_key, v.size_bytes = key, dest.stat().st_size
    db.commit()
    queue.enqueue(db, "ingest", {"video_id": v.id}, campaign_id=cid, ref_type="video", ref_id=v.id, label=f"Import · {src.name}", priority=2)
    return video_out(db, v)


@router.post("/api/campaigns/{cid}/videos/import-url", response_model=schemas.VideoOut, status_code=201)
def import_url(cid: int, body: schemas.ImportUrlIn, db: Session = Depends(get_db)):
    get_campaign(db, cid)
    if not body.url.lower().startswith(("http://", "https://")):
        raise HTTPException(422, "Enter a full http(s) URL.")
    v = _new_video(db, cid, body.url.split("?")[0].rsplit("/", 1)[-1] or "download", "url", body.url, body.source_confirmed)
    queue.enqueue(db, "import_url", {"video_id": v.id, "url": body.url}, campaign_id=cid, ref_type="video", ref_id=v.id,
                  label=f"Download · {body.url[:80]}", priority=2)
    return video_out(db, v)


@router.get("/api/videos/{vid}", response_model=schemas.VideoOut)
def read_video(vid: int, db: Session = Depends(get_db)):
    return video_out(db, get_video(db, vid))


@router.patch("/api/videos/{vid}", response_model=schemas.VideoOut)
def patch_video(vid: int, body: schemas.VideoPatch, db: Session = Depends(get_db)):
    v = get_video(db, vid)
    for k, val in body.model_dump(exclude_unset=True).items():
        setattr(v, k, val)
    db.commit()
    return video_out(db, v)


@router.delete("/api/videos/{vid}", status_code=204)
def delete_video(vid: int, db: Session = Depends(get_db)):
    v = get_video(db, vid)
    clip_ids = [c.id for c in v.clips]
    active = db.scalar(select(m.Job.id).where(m.Job.ref_type == "video", m.Job.ref_id == vid, m.Job.status.in_(("queued", "running"))).limit(1))
    if active:
        queue.cancel(active)
    db.delete(v)
    db.commit()
    st = get_storage()
    st.delete_prefix(f"sources/{vid}")
    for i in clip_ids:
        st.delete_prefix(f"clips/{i}")
