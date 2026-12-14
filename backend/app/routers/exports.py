from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m, schemas
from ..db import get_db
from ..jobs.queue import queue
from ..services import naming, platforms
from ..storage import get_storage

router = APIRouter(prefix="/api/exports", tags=["exports"])


def export_out(db: Session, e: m.Export) -> schemas.ExportOut:
    o = schemas.ExportOut.model_validate(e)
    if e.status == "ready" and e.storage_key:
        o.download_url = f"/api/exports/{e.id}/download"
    job = db.scalar(select(m.Job).where(m.Job.ref_type == "export", m.Job.ref_id == e.id).order_by(m.Job.id.desc()).limit(1))
    if job:
        o.job_id = job.id
        if job.status in ("queued", "running"):
            o.progress = job.progress
    return o


@router.get("/profiles")
def profiles():
    return {"profiles": [{"id": k, "label": v["label"], "description": v["description"], "settings": v["settings"]} for k, v in platforms.PROFILES.items()],
            "default_template": naming.DEFAULT_TEMPLATE, "tokens": sorted(naming.TOKENS)}


@router.post("/check-template")
def check_template(body: dict):
    tpl = str(body.get("template") or "")
    try:
        naming.validate_template(tpl)
        ex = naming.render_stem(tpl, {"campaign": "Money Talks", "creator": "Andrei", "title": "Why discipline wins", "source": "episode-12.mp4",
                                      "n": 7, "id": 42, "score": 87.4, "duration": 31.2})
        return {"ok": True, "example": ex + ".mp4"}
    except naming.TemplateError as e:
        return {"ok": False, "error": str(e)}


@router.post("", response_model=schemas.ExportOut, status_code=202)
def create_export(body: schemas.ExportIn, db: Session = Depends(get_db)):
    template = (body.filename_template or "").strip() or naming.DEFAULT_TEMPLATE
    try:
        naming.validate_template(template)
    except naming.TemplateError as e:
        raise HTTPException(422, str(e))
    q = select(m.Clip).where(m.Clip.status == "ready")
    if body.clip_ids:
        q = q.where(m.Clip.id.in_(body.clip_ids))
    elif body.video_id:
        q = q.where(m.Clip.video_id == body.video_id)
    elif body.campaign_id:
        q = q.where(m.Clip.campaign_id == body.campaign_id)
    else:
        raise HTTPException(422, "Select clips, a source video, or a campaign to export.")
    if body.only_approved:
        q = q.where(m.Clip.approval == "approved")
    clips = list(db.scalars(q.order_by(m.Clip.campaign_id, m.Clip.number)))
    if not clips:
        raise HTTPException(409, "No rendered clips match this selection. Clips must finish rendering before export.")
    campaign_ids = {c.campaign_id for c in clips}
    enc = platforms.resolve(body.profile, body.settings.model_dump(exclude_none=True))
    include = [k for k, v in body.include.model_dump().items() if v]
    e = m.Export(campaign_id=next(iter(campaign_ids)) if len(campaign_ids) == 1 else None, clip_ids=[c.id for c in clips],
                 settings={**enc, **({"profile": body.profile} if body.profile else {}), "filename_template": template, "include": include},
                 status="queued", kind="zip" if (len(clips) > 1 or include) else "file")
    db.add(e)
    db.commit()
    queue.enqueue(db, "export", {"export_id": e.id, "settings": enc, "template": template, "include": include,
                                 "allow_noncompliant": body.allow_noncompliant},
                  campaign_id=e.campaign_id, ref_type="export", ref_id=e.id, label=f"Export {len(clips)} clip(s)", priority=3)
    return export_out(db, e)


@router.get("", response_model=list[schemas.ExportOut])
def list_exports(db: Session = Depends(get_db)):
    return [export_out(db, e) for e in db.scalars(select(m.Export).order_by(m.Export.id.desc()).limit(100))]


@router.get("/{eid}", response_model=schemas.ExportOut)
def read_export(eid: int, db: Session = Depends(get_db)):
    e = db.get(m.Export, eid)
    if not e:
        raise HTTPException(404, "Export not found")
    return export_out(db, e)


@router.get("/{eid}/download")
def download(eid: int, db: Session = Depends(get_db)):
    e = db.get(m.Export, eid)
    if not e or e.status != "ready" or not e.storage_key or not get_storage().exists(e.storage_key):
        raise HTTPException(404, "This export is not available (not finished, failed, or deleted).")
    return FileResponse(get_storage().local_path(e.storage_key), filename=e.filename,
                        media_type="application/zip" if e.kind == "zip" else "video/mp4")


@router.delete("/{eid}", status_code=204)
def delete_export(eid: int, db: Session = Depends(get_db)):
    e = db.get(m.Export, eid)
    if e:
        get_storage().delete_prefix(f"exports/{eid}")
        db.delete(e)
        db.commit()
