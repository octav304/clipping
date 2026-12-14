from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m, schemas
from ..db import get_db
from ..serializers import campaign_out, clip_out, video_out
from ..services import compliance
from ..storage import get_storage

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])


def get_campaign(db: Session, cid: int) -> m.Campaign:
    c = db.get(m.Campaign, cid)
    if not c:
        raise HTTPException(404, "Campaign not found")
    return c


@router.get("", response_model=list[schemas.CampaignOut])
def list_campaigns(status: str | None = None, db: Session = Depends(get_db)):
    q = select(m.Campaign).order_by(m.Campaign.updated_at.desc())
    if status:
        q = q.where(m.Campaign.status == status)
    return [campaign_out(db, c) for c in db.scalars(q)]


@router.post("", response_model=schemas.CampaignOut, status_code=201)
def create_campaign(body: schemas.CampaignIn, db: Session = Depends(get_db)):
    try:
        body.check()
    except ValueError as e:
        raise HTTPException(422, str(e))
    if body.preset_id is None:
        basic = db.scalar(select(m.Preset).where(m.Preset.key == "basic"))
        body.preset_id = basic.id if basic else None
    c = m.Campaign(**body.model_dump())
    db.add(c)
    db.commit()
    return campaign_out(db, c)


@router.get("/{cid}", response_model=schemas.CampaignOut)
def read_campaign(cid: int, db: Session = Depends(get_db)):
    return campaign_out(db, get_campaign(db, cid))


@router.patch("/{cid}", response_model=schemas.CampaignOut)
def update_campaign(cid: int, body: schemas.CampaignPatch, db: Session = Depends(get_db)):
    c = get_campaign(db, cid)
    data = body.model_dump(exclude_unset=True)
    if "hashtags" in data:
        data["hashtags"] = schemas.CampaignIn(name="x", hashtags=data["hashtags"]).hashtags
    if "mentions" in data:
        data["mentions"] = schemas.CampaignIn(name="x", mentions=data["mentions"]).mentions
    for k, v in data.items():
        setattr(c, k, v)
    if c.min_duration > c.max_duration:
        raise HTTPException(422, "Minimum duration cannot be greater than maximum duration.")
    db.commit()
    return campaign_out(db, c)


@router.delete("/{cid}", status_code=204)
def delete_campaign(cid: int, db: Session = Depends(get_db)):
    c = get_campaign(db, cid)
    st = get_storage()
    ids = [v.id for v in c.videos]
    clip_ids = [x.id for x in c.clips]
    db.delete(c)
    db.commit()
    for i in ids:
        st.delete_prefix(f"sources/{i}")
    for i in clip_ids:
        st.delete_prefix(f"clips/{i}")


@router.get("/{cid}/videos", response_model=list[schemas.VideoOut])
def campaign_videos(cid: int, db: Session = Depends(get_db)):
    get_campaign(db, cid)
    vs = db.scalars(select(m.SourceVideo).where(m.SourceVideo.campaign_id == cid).order_by(m.SourceVideo.id.desc()))
    return [video_out(db, v) for v in vs]


@router.get("/{cid}/clips", response_model=list[schemas.ClipOut])
def campaign_clips(cid: int, db: Session = Depends(get_db)):
    c = get_campaign(db, cid)
    cl = db.scalars(select(m.Clip).where(m.Clip.campaign_id == cid).order_by(m.Clip.number))
    return [clip_out(db, x, campaign=c) for x in cl]


@router.get("/{cid}/exports", response_model=list[schemas.ExportOut])
def campaign_exports(cid: int, db: Session = Depends(get_db)):
    from .exports import export_out

    get_campaign(db, cid)
    es = db.scalars(select(m.Export).where(m.Export.campaign_id == cid).order_by(m.Export.id.desc()))
    return [export_out(db, e) for e in es]


@router.get("/{cid}/checklist")
def campaign_checklist(cid: int, db: Session = Depends(get_db)):
    c = get_campaign(db, cid)
    return [{"id": i, "label": l} for i, l in compliance.requirement_items(c)]


@router.post("/{cid}/autopilot")
def autopilot(cid: int, body: schemas.AutopilotIn = schemas.AutopilotIn(), db: Session = Depends(get_db)):
    """Queue transcribe (only if needed) → find moments → approve the best → render, for each chosen video."""
    from sqlalchemy import select as sel

    from ..jobs.queue import queue
    from ..services.analysis import llm as llmmod
    from ..services.transcription import registry

    camp = get_campaign(db, cid)
    q = sel(m.SourceVideo).where(m.SourceVideo.campaign_id == cid)
    if body.video_ids:
        q = q.where(m.SourceVideo.id.in_(body.video_ids))
    videos = list(db.scalars(q.order_by(m.SourceVideo.id)))
    if body.video_ids:
        missing = set(body.video_ids) - {v.id for v in videos}
        if missing:
            raise HTTPException(404, f"Video(s) {sorted(missing)} are not in this campaign.")
    skipped: list[dict] = []
    todo: list[m.SourceVideo] = []
    for v in videos:
        busy = db.scalar(sel(m.Job.id).where(m.Job.ref_type == "video", m.Job.ref_id == v.id,
                                              m.Job.type.in_(("transcribe", "analyze", "autopilot_select")),
                                              m.Job.status.in_(("queued", "running"))).limit(1))
        has_work = db.scalar(sel(m.Candidate.id).where(m.Candidate.video_id == v.id).limit(1)) or \
            db.scalar(sel(m.Clip.id).where(m.Clip.video_id == v.id).limit(1))
        if v.import_status != "done":
            skipped.append({"video_id": v.id, "reason": "still importing or failed to import"})
        elif busy:
            skipped.append({"video_id": v.id, "reason": "already being processed"})
        elif has_work and not body.video_ids:
            skipped.append({"video_id": v.id, "reason": "already has moments or clips (select it explicitly to run again)"})
        else:
            todo.append(v)
    if not todo:
        raise HTTPException(409, "Nothing to do: " + ("; ".join(f"video {s['video_id']} {s['reason']}" for s in skipped) or
                                                       "this campaign has no videos yet."))
    try:
        llmmod.resolve_name(body.llm_provider)
    except llmmod.LLMUnavailable as e:
        raise HTTPException(412, str(e))
    needs_stt = [v for v in todo if not db.scalar(sel(m.Transcript.id).where(m.Transcript.video_id == v.id))]
    if needs_stt:
        ok, why = registry.get_provider(None).available()
        if not ok:
            raise HTTPException(412, f"{len(needs_stt)} video(s) have no transcript and speech-to-text is not available: {why} "
                                     "You can also import an SRT/VTT transcript for each video.")
    jobs = []
    for v in todo:
        dep = None
        if v in needs_stt:
            v.transcript_status = "queued"
            dep = queue.enqueue(db, "transcribe", {"video_id": v.id, "language": body.language}, campaign_id=cid, ref_type="video",
                                ref_id=v.id, label=f"Autopilot · transcribe · {v.filename}", priority=1)
        v.analysis_status = "queued"
        db.commit()
        an = queue.enqueue(db, "analyze", {"video_id": v.id, "llm_provider": body.llm_provider, "language": body.language,
                                           "target_clips": body.max_clips_per_video}, campaign_id=cid, ref_type="video", ref_id=v.id,
                           label=f"Autopilot · find moments · {v.filename}", depends_on=dep.id if dep else None, priority=1)
        sel_job = queue.enqueue(db, "autopilot_select", {"video_id": v.id, "min_score": body.min_score, "generate": body.generate,
                                                         "max_clips_per_video": body.max_clips_per_video, "preset_id": body.preset_id,
                                                         "settings": body.settings}, campaign_id=cid, ref_type="video", ref_id=v.id,
                                label=f"Autopilot · pick & render · {v.filename}", depends_on=an.id, priority=1)
        jobs += [j.id for j in (dep, an, sel_job) if j]
    return {"videos": [v.id for v in todo], "jobs": jobs, "skipped": skipped}
