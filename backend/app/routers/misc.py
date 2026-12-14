"""Dashboard, jobs, presets, system status and media file serving."""
from __future__ import annotations

import mimetypes
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m, schemas
from ..config import get_settings
from ..db import get_db
from ..jobs.queue import queue
from ..serializers import campaign_out, video_out
from ..services import media
from ..services.render.presets import ASPECTS, BUILTIN_PRESETS, CAPTION_PRESETS, DEFAULT_SETTINGS, resolve_settings
from ..storage import get_storage

router = APIRouter(tags=["misc"])
S = get_settings()


# ------------------------------------------------------------------ dashboard
@router.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    count = lambda q: db.scalar(q) or 0  # noqa: E731
    stats = {
        "total_projects": count(select(func.count()).select_from(m.SourceVideo)),
        "active_campaigns": count(select(func.count()).select_from(m.Campaign).where(m.Campaign.status == "active")),
        "total_campaigns": count(select(func.count()).select_from(m.Campaign)),
        "total_clips": count(select(func.count()).select_from(m.Clip)),
        "approved_clips": count(select(func.count()).select_from(m.Clip).where(m.Clip.approval == "approved")),
        "pending_review": count(select(func.count()).select_from(m.Clip).where(m.Clip.approval == "pending", m.Clip.status == "ready")),
        "failed_jobs": count(select(func.count()).select_from(m.Job).where(m.Job.status == "failed")),
        "exported_clips": count(select(func.count()).select_from(m.Clip).where(m.Clip.export_status == "exported")),
    }
    recent = db.scalars(select(m.SourceVideo).order_by(m.SourceVideo.id.desc()).limit(8))
    active_jobs = db.scalars(select(m.Job).where(m.Job.status.in_(("queued", "running"))).order_by(m.Job.id.asc()).limit(50))
    return {
        "stats": stats,
        "recent_projects": [video_out(db, v).model_dump(mode="json") for v in recent],
        "queue": [schemas.JobOut.model_validate(j).model_dump(mode="json") for j in active_jobs],
        "campaigns": [campaign_out(db, c).model_dump(mode="json")
                      for c in db.scalars(select(m.Campaign).where(m.Campaign.status == "active").order_by(m.Campaign.updated_at.desc()).limit(6))],
    }


# ----------------------------------------------------------------------- jobs
@router.get("/api/jobs", response_model=list[schemas.JobOut])
def list_jobs(status: str | None = None, campaign_id: int | None = None, type: str | None = None, limit: int = 100, db: Session = Depends(get_db)):
    q = select(m.Job).order_by(m.Job.id.desc()).limit(min(limit, 500))
    if status:
        q = q.where(m.Job.status.in_(status.split(",")))
    if campaign_id:
        q = q.where(m.Job.campaign_id == campaign_id)
    if type:
        q = q.where(m.Job.type == type)
    return list(db.scalars(q))


@router.get("/api/jobs/{jid}", response_model=schemas.JobDetail)
def job_detail(jid: int, db: Session = Depends(get_db)):
    j = db.get(m.Job, jid)
    if not j:
        raise HTTPException(404, "Job not found")
    return j


@router.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: int):
    if not queue.cancel(jid):
        raise HTTPException(409, "Job is not running or queued.")
    return {"ok": True}


@router.post("/api/jobs/{jid}/retry")
def retry_job(jid: int):
    if not queue.retry(jid):
        raise HTTPException(409, "Only failed or cancelled jobs can be retried.")
    return {"ok": True}


@router.post("/api/jobs/cancel-all")
def cancel_all(campaign_id: int | None = None, type: str | None = None, db: Session = Depends(get_db)):
    q = select(m.Job.id).where(m.Job.status.in_(("queued", "running")))
    if campaign_id:
        q = q.where(m.Job.campaign_id == campaign_id)
    if type:
        q = q.where(m.Job.type == type)
    ids = list(db.scalars(q))
    return {"cancelled": sum(queue.cancel(i) for i in ids)}


@router.post("/api/jobs/retry-failed")
def retry_failed(campaign_id: int | None = None, type: str | None = None, db: Session = Depends(get_db)):
    q = select(m.Job.id).where(m.Job.status.in_(("failed", "cancelled")))
    if campaign_id:
        q = q.where(m.Job.campaign_id == campaign_id)
    if type:
        q = q.where(m.Job.type == type)
    return {"retried": sum(queue.retry(i) for i in list(db.scalars(q)))}


@router.delete("/api/jobs/finished")
def clear_finished(db: Session = Depends(get_db)):
    n = db.query(m.Job).filter(m.Job.status.in_(("succeeded", "cancelled"))).delete(synchronize_session=False)
    db.commit()
    return {"deleted": n}


# -------------------------------------------------------------------- presets
@router.get("/api/presets", response_model=list[schemas.PresetOut])
def list_presets(db: Session = Depends(get_db)):
    return list(db.scalars(select(m.Preset).order_by(m.Preset.builtin.desc(), m.Preset.id)))


@router.post("/api/presets", response_model=schemas.PresetOut, status_code=201)
def create_preset(body: schemas.PresetIn, db: Session = Depends(get_db)):
    p = m.Preset(name=body.name, description=body.description, settings=body.settings, builtin=False)
    db.add(p)
    db.commit()
    return p


@router.put("/api/presets/{pid}", response_model=schemas.PresetOut)
def update_preset(pid: int, body: schemas.PresetIn, db: Session = Depends(get_db)):
    p = db.get(m.Preset, pid)
    if not p:
        raise HTTPException(404, "Preset not found")
    if p.builtin:
        raise HTTPException(403, "Built-in presets are read-only. Duplicate it to customise.")
    p.name, p.description, p.settings = body.name, body.description, body.settings
    db.commit()
    return p


@router.delete("/api/presets/{pid}", status_code=204)
def delete_preset(pid: int, db: Session = Depends(get_db)):
    p = db.get(m.Preset, pid)
    if not p:
        raise HTTPException(404, "Preset not found")
    if p.builtin:
        raise HTTPException(403, "Built-in presets cannot be deleted.")
    db.delete(p)
    db.commit()


@router.get("/api/settings-schema")
def settings_schema():
    return {"defaults": DEFAULT_SETTINGS, "caption_presets": CAPTION_PRESETS, "aspects": ASPECTS,
            "fonts": ["Inter", "Roboto", "Montserrat", "DejaVu Sans"],
            "weights": ["regular", "semibold", "bold", "extrabold", "black"]}


# --------------------------------------------------------------------- system
@router.get("/api/system")
def system_status():
    from ..services.analysis import llm
    from ..services.transcription import registry

    return {
        "ffmpeg": media.ffmpeg_available(),
        "concurrency": queue.limits,
        "stt": registry.describe(),
        "llm": llm.describe(),
        "data_dir": str(S.data_dir),
        "database": S.db_url.split(":", 1)[0],
        "ai": ai_status(),
        "version": S.app_version,
    }


def ai_status() -> dict:
    from ..services import hardware, models

    hw = hardware.detect()
    return {"models": models.status(), "hardware": hw.to_dict(),
            "whisper_plan": hardware.whisper_plan(hw, device=S.whisper_device, compute_type=S.whisper_compute_type)}


@router.get("/api/system/ai")
def system_ai():
    return ai_status()


@router.post("/api/system/ai/selftest")
def ai_selftest(deep: bool = False):
    """Really loads the bundled language model, asks it a question and reports what ran where. Used by the installer test."""
    import time

    from ..services import models
    from ..services.analysis import llm
    from ..services.analysis.local_llm import SERVER, LocalLLM

    t0 = time.time()
    out: dict = {"integrity": models.verify(deep=deep)}
    try:
        m = LocalLLM()
        schema = {"type": "object", "properties": {"answer": {"type": "integer"}}, "required": ["answer"]}
        r = m.complete_json("Answer with JSON only.", "What is 2 + 3? Reply {\"answer\": <number>}.", "t", "d", schema)
        out.update(ok=True, model=m.model, backend=SERVER.plan.get("backend"), gpu_layers=SERVER.plan.get("gpu_layers"), notes=SERVER.plan.get("notes"),
                   answer=r.get("answer"), seconds=round(time.time() - t0, 1))
    except llm.LLMUnavailable as e:
        out.update(ok=False, error=str(e))
    return out


# ---------------------------------------------------------------- media files
def _file(key: str | None, name: str | None = None, download: bool = False):
    if not key or not get_storage().exists(key):
        raise HTTPException(404, "File not available")
    path = get_storage().local_path(key)
    mt = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=mt, filename=name if download else None, content_disposition_type="attachment" if download else "inline")


@router.get("/api/media/videos/{vid}/thumbnail")
def video_thumb(vid: int, db: Session = Depends(get_db)):
    v = db.get(m.SourceVideo, vid)
    return _file(v.thumbnail_key if v else None)


@router.get("/api/media/videos/{vid}/proxy")
def video_proxy(vid: int, db: Session = Depends(get_db)):
    v = db.get(m.SourceVideo, vid)
    return _file((v.proxy_key or v.storage_key) if v else None)


@router.get("/api/media/videos/{vid}/original")
def video_original(vid: int, db: Session = Depends(get_db)):
    v = db.get(m.SourceVideo, vid)
    return _file(v.storage_key if v else None)


@router.get("/api/media/clips/{cid}/thumbnail")
def clip_thumb(cid: int, db: Session = Depends(get_db)):
    c = db.get(m.Clip, cid)
    return _file(c.thumbnail_key if c else None)


@router.get("/api/media/clips/{cid}/video")
def clip_video(cid: int, db: Session = Depends(get_db)):
    c = db.get(m.Clip, cid)
    return _file(c.output_key if c else None)


@router.get("/api/system/diagnostics")
def diagnostics(db: Session = Depends(get_db)):
    """A small zip for bug reports: logs, versions, hardware, AI component status and recent job errors. No videos, no API keys."""
    import io
    import json
    import platform
    import zipfile
    from datetime import datetime

    from fastapi.responses import Response

    from ..services import models
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((S.data_dir / "logs").glob("*")) if (S.data_dir / "logs").is_dir() else []:
            if f.is_file():
                z.write(f, f"logs/{f.name}")
        jobs = db.scalars(select(m.Job).order_by(m.Job.id.desc()).limit(200))
        info = {"app_version": S.app_version, "created": datetime.utcnow().isoformat() + "Z", "python": platform.python_version(),
                "os": platform.platform(), "ai": ai_status(), "offline": S.offline, "llm_provider": S.llm_provider,
                "jobs": [{"id": j.id, "type": j.type, "status": j.status, "error": j.error, "attempts": j.attempts,
                          "created": j.created_at.isoformat() if j.created_at else None} for j in jobs],
                "models_integrity": models.verify(deep=False)}
        z.writestr("system.json", json.dumps(info, indent=1, default=str))
    name = f"clipfactory-diagnostics-{datetime.utcnow():%Y%m%d-%H%M%S}.zip"
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})
