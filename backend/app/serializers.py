"""ORM → API models with computed fields (URLs, counts, filenames)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m, schemas
from .utils import clip_filename


def video_out(db: Session, v: m.SourceVideo, with_counts: bool = True) -> schemas.VideoOut:
    o = schemas.VideoOut.model_validate(v)
    if v.thumbnail_key:
        o.thumbnail_url = f"/api/media/videos/{v.id}/thumbnail"
    if v.storage_key:
        o.video_url = f"/api/media/videos/{v.id}/original"
        o.proxy_url = f"/api/media/videos/{v.id}/proxy" if v.proxy_key else o.video_url
    if with_counts:
        o.candidate_count = db.scalar(select(func.count()).select_from(m.Candidate).where(m.Candidate.video_id == v.id)) or 0
        o.clip_count = db.scalar(select(func.count()).select_from(m.Clip).where(m.Clip.video_id == v.id)) or 0
    if v.campaign:
        o.campaign_name = v.campaign.name
    return o


def campaign_out(db: Session, c: m.Campaign) -> schemas.CampaignOut:
    o = schemas.CampaignOut.model_validate(c)
    o.video_count = db.scalar(select(func.count()).select_from(m.SourceVideo).where(m.SourceVideo.campaign_id == c.id)) or 0
    rows = db.execute(select(m.Clip.approval, m.Clip.export_status, func.count()).where(m.Clip.campaign_id == c.id)
                      .group_by(m.Clip.approval, m.Clip.export_status)).all()
    for approval, exp, n in rows:
        o.clip_count += n
        if approval == "approved":
            o.approved_count += n
        if approval == "pending":
            o.pending_count += n
        if exp == "exported":
            o.exported_count += n
    return o


def clip_out(db: Session, c: m.Clip, *, campaign: m.Campaign | None = None, with_compliance: bool = True) -> schemas.ClipOut:
    from .services import compliance, renderer_hash  # local import to avoid cycles

    o = schemas.ClipOut.model_validate(c)
    o.duration = round(max(0.0, c.end - c.start), 3)
    camp = campaign or c.campaign
    v = c.video
    o.campaign_name = camp.name if camp else None
    o.source_name = v.filename if v else None
    o.filename = clip_filename(camp.name, camp.creator, c.number) if camp else None
    stamp = int(c.updated_at.timestamp()) if c.updated_at else 0
    if c.thumbnail_key:
        o.thumbnail_url = f"/api/media/clips/{c.id}/thumbnail?v={stamp}"
    if c.output_key and c.status == "ready":
        o.video_url = f"/api/media/clips/{c.id}/video?v={stamp}"
    o.needs_render = c.status in ("ready",) and c.render_hash != renderer_hash.clip_hash(db, c)
    if with_compliance and camp:
        o.compliance = compliance.check_clip(db, camp, c)
    job = db.scalar(select(m.Job).where(m.Job.ref_type == "clip", m.Job.ref_id == c.id, m.Job.type == "render_clip")
                    .order_by(m.Job.id.desc()).limit(1))
    if job and job.status in ("queued", "running"):
        o.job_id, o.progress = job.id, job.progress
    return o
