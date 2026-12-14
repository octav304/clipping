"""Reusable assets: logo/watermark images and background-music tracks.

Assets are immutable (to change one, upload a new one): clip settings reference an asset id, and
the render hash therefore stays truthful about what a rendered clip contains."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..db import get_db
from ..services import media
from ..storage import get_storage

router = APIRouter(prefix="/api/assets", tags=["assets"])

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
MAX_BYTES = {"logo": 25 * 1024 * 1024, "music": 200 * 1024 * 1024}


class AssetOut(BaseModel):
    id: int
    kind: str
    name: str
    size_bytes: int
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    url: str
    in_use: int = 0


def clips_using(db: Session, asset_id: int) -> int:
    n = 0
    for (settings,) in db.execute(select(m.Clip.settings)):
        st = settings or {}
        if (st.get("branding", {}).get("logo", {}) or {}).get("asset_id") == asset_id and st.get("branding", {}).get("logo", {}).get("enabled"):
            n += 1
        elif (st.get("music", {}) or {}).get("asset_id") == asset_id and st.get("music", {}).get("enabled"):
            n += 1
    return n


def out(db: Session, a: m.Asset, with_usage: bool = False) -> AssetOut:
    return AssetOut(id=a.id, kind=a.kind, name=a.name, size_bytes=a.size_bytes, duration=a.duration, width=a.width, height=a.height,
                    url=f"/api/assets/{a.id}/file", in_use=clips_using(db, a.id) if with_usage else 0)


@router.get("", response_model=list[AssetOut])
def list_assets(kind: str | None = None, db: Session = Depends(get_db)):
    q = select(m.Asset).order_by(m.Asset.id.desc())
    if kind:
        q = q.where(m.Asset.kind == kind)
    return [out(db, a, with_usage=True) for a in db.scalars(q)]


@router.post("", response_model=AssetOut, status_code=201)
def upload_asset(kind: str = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db)):
    if kind not in ("logo", "music"):
        raise HTTPException(422, "kind must be 'logo' or 'music'.")
    name = os.path.basename(file.filename or kind)
    ext = Path(name).suffix.lower()
    allowed = IMAGE_EXTS if kind == "logo" else AUDIO_EXTS
    if ext not in allowed:
        raise HTTPException(415, f"Unsupported {kind} file '{ext or name}'. Supported: {', '.join(sorted(allowed))}")
    a = m.Asset(kind=kind, name=name, storage_key="pending")
    db.add(a)
    db.commit()
    db.refresh(a)
    storage = get_storage()
    key = f"assets/{a.id}/file{ext}"

    def fail(code: int, msg: str):
        db.delete(a)
        db.commit()
        storage.delete_prefix(f"assets/{a.id}")
        raise HTTPException(code, msg)

    try:
        size = storage.save_stream(key, file.file)
    except Exception as e:  # noqa: BLE001
        fail(500, f"Could not store the file: {e}")
    if size == 0:
        fail(400, "The uploaded file is empty.")
    if size > MAX_BYTES[kind]:
        fail(413, f"File too large (limit {MAX_BYTES[kind] // 1024 // 1024} MB).")
    try:
        if kind == "logo":
            info = media.probe_image(storage.local_path(key))
            a.width, a.height = info["width"], info["height"]
        else:
            a.duration = media.probe_audio(storage.local_path(key))["duration"]
    except media.MediaError as e:
        fail(422, str(e))
    a.storage_key, a.size_bytes = key, size
    a.content_type = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".mp3": "audio/mpeg",
                      ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".flac": "audio/flac",
                      ".opus": "audio/ogg"}.get(ext, "application/octet-stream")
    db.commit()
    return out(db, a)


@router.get("/{aid}/file")
def asset_file(aid: int, db: Session = Depends(get_db)):
    a = db.get(m.Asset, aid)
    if not a or not get_storage().exists(a.storage_key):
        raise HTTPException(404, "Asset not found")
    return FileResponse(get_storage().local_path(a.storage_key), media_type=a.content_type or None)


@router.delete("/{aid}", status_code=204)
def delete_asset(aid: int, force: bool = False, db: Session = Depends(get_db)):
    a = db.get(m.Asset, aid)
    if not a:
        raise HTTPException(404, "Asset not found")
    used = clips_using(db, aid)
    if used and not force:
        raise HTTPException(409, f"{used} clip(s) use this {a.kind}. Remove it from them first, or delete anyway (those clips will fail to re-render).")
    get_storage().delete_prefix(f"assets/{aid}")
    db.delete(a)
    db.commit()
