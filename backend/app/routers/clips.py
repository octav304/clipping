from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m, schemas
from ..db import get_db
from ..jobs.queue import queue
from ..serializers import clip_out
from ..services import clips as clipsvc
from ..services.render.presets import resolve_settings
from ..storage import get_storage
from ..utils import deep_merge

router = APIRouter(prefix="/api/clips", tags=["clips"])


def get_clip(db: Session, cid: int) -> m.Clip:
    c = db.get(m.Clip, cid)
    if not c:
        raise HTTPException(404, "Clip not found")
    return c


@router.get("", response_model=list[schemas.ClipOut])
def list_clips(campaign_id: int | None = None, video_id: int | None = None, approval: str | None = None, status: str | None = None,
               export_status: str | None = None, category: str | None = None, min_score: float | None = None, max_score: float | None = None,
               min_duration: float | None = None, max_duration: float | None = None, q: str | None = None, sort: str = "number",
               db: Session = Depends(get_db)):
    st = select(m.Clip)
    if campaign_id:
        st = st.where(m.Clip.campaign_id == campaign_id)
    if video_id:
        st = st.where(m.Clip.video_id == video_id)
    if approval:
        st = st.where(m.Clip.approval.in_(approval.split(",")))
    if status:
        st = st.where(m.Clip.status.in_(status.split(",")))
    if export_status:
        st = st.where(m.Clip.export_status == export_status)
    if category:
        st = st.where(m.Clip.category == category)
    if min_score is not None:
        st = st.where(m.Clip.score >= min_score)
    if max_score is not None:
        st = st.where(m.Clip.score <= max_score)
    if min_duration is not None:
        st = st.where((m.Clip.end - m.Clip.start) >= min_duration)
    if max_duration is not None:
        st = st.where((m.Clip.end - m.Clip.start) <= max_duration)
    if q:
        st = st.where(m.Clip.title.ilike(f"%{q}%"))
    order = {"score": m.Clip.score.desc(), "newest": m.Clip.id.desc(), "duration": (m.Clip.end - m.Clip.start).desc()}.get(sort, m.Clip.campaign_id.asc())
    st = st.order_by(order, m.Clip.number.asc()) if sort == "number" else st.order_by(order)
    return [clip_out(db, c) for c in db.scalars(st)]


@router.get("/{cid}", response_model=schemas.ClipOut)
def read_clip(cid: int, db: Session = Depends(get_db)):
    return clip_out(db, get_clip(db, cid))


@router.get("/{cid}/caption-words")
def caption_words(cid: int, db: Session = Depends(get_db)):
    c = get_clip(db, cid)
    return {"custom": c.caption_words is not None, "words": clipsvc.effective_caption_words(db, c)}


def _apply_patch(db: Session, c: m.Clip, body: schemas.ClipPatch) -> None:
    d = body.model_dump(exclude_unset=True)
    if "start" in d or "end" in d:
        s, e = d.get("start", c.start), d.get("end", c.end)
        dur = c.video.duration or 0
        if s < 0 or e - s < 1.0 or (dur and e > dur + 0.05):
            raise HTTPException(422, "Invalid start/end: clips must be at least 1s and inside the source video.")
        c.start, c.end = round(s, 3), round(e, 3)
    if d.get("settings"):
        try:
            c.settings = clipsvc.patch_settings(c, d["settings"])
        except ValueError as ex:
            raise HTTPException(422, str(ex))
    if "preset_id" in d:
        c.preset_id = d["preset_id"]
    for k in ("title", "category", "post_text", "approval"):
        if k in d and d[k] is not None:
            setattr(c, k, d[k])
    if "cover_time" in d:
        ct = d["cover_time"]
        if ct is not None and (ct < 0 or (c.out_duration and ct > c.out_duration)):
            raise HTTPException(422, "cover_time must be inside the clip.")
        c.cover_time = ct
    if "caption_words" in d:
        c.caption_words = d["caption_words"]
    if d.get("manual_checks") is not None:
        c.manual_checks = {**(c.manual_checks or {}), **d["manual_checks"]}


@router.patch("/{cid}", response_model=schemas.ClipOut)
def patch_clip(cid: int, body: schemas.ClipPatch, db: Session = Depends(get_db)):
    c = get_clip(db, cid)
    _apply_patch(db, c, body)
    db.commit()
    return clip_out(db, c)


@router.post("/{cid}/render", response_model=schemas.ClipOut)
def render_clip(cid: int, force: bool = False, db: Session = Depends(get_db)):
    c = get_clip(db, cid)
    active = db.scalar(select(m.Job.id).where(m.Job.ref_type == "clip", m.Job.ref_id == cid, m.Job.status.in_(("queued", "running"))).limit(1))
    if not active:
        clipsvc.enqueue_render(db, c, force=force, priority=3)
    return clip_out(db, c)


@router.post("/{cid}/regenerate-captions", response_model=schemas.ClipOut)
def regenerate_captions(cid: int, db: Session = Depends(get_db)):
    c = get_clip(db, cid)
    c.caption_words = None
    db.commit()
    return clip_out(db, c)


MIN_PART = 3.0


def _copy_clip(db: Session, src: m.Clip, *, start: float, end: float, title: str, settings: dict, caption_words, preset_id) -> m.Clip:
    new = m.Clip(campaign_id=src.campaign_id, video_id=src.video_id, candidate_id=None, number=clipsvc.next_number(db, src.campaign_id),
                 title=title, category=src.category, score=src.score, start=round(start, 3), end=round(end, 3), preset_id=preset_id,
                 settings=settings, caption_words=caption_words, post_text=src.post_text or clipsvc.default_post_text(src.campaign, title))
    db.add(new)
    db.commit()
    db.refresh(new)
    return new


@router.post("/{cid}/duplicate", response_model=schemas.ClipOut, status_code=201)
def duplicate_clip(cid: int, body: schemas.DuplicateIn = schemas.DuplicateIn(), db: Session = Depends(get_db)):
    """Same moment, another look: a copy with its own settings (e.g. a different caption style or layout) that is rendered separately."""
    import copy

    src = get_clip(db, cid)
    if body.preset_id:
        preset = clipsvc.preset_for(db, src.campaign, body.preset_id)
        if not preset:
            raise HTTPException(404, "Preset not found")
        settings = clipsvc.settings_for(src.campaign, preset, body.settings)
        pid = preset.id
    else:
        settings = copy.deepcopy(src.settings)
        if body.settings:
            settings = clipsvc.deep_merge(settings, body.settings)
        pid = src.preset_id
    new = _copy_clip(db, src, start=src.start, end=src.end, title=(body.title or f"{src.title} (variant)")[:300], settings=settings,
                     caption_words=copy.deepcopy(src.caption_words), preset_id=pid)
    clipsvc.enqueue_render(db, new, priority=2)
    return clip_out(db, new)


@router.post("/{cid}/split", response_model=list[schemas.ClipOut])
def split_clip(cid: int, body: schemas.SplitIn, db: Session = Depends(get_db)):
    """Cut a clip into two at a source-video time. The original keeps the first part; both are re-rendered."""
    import copy

    c = get_clip(db, cid)
    at = round(body.at, 3)
    if at < c.start + MIN_PART or at > c.end - MIN_PART:
        raise HTTPException(422, f"Split inside the clip ({c.start + MIN_PART:.1f}s – {c.end - MIN_PART:.1f}s of the source video); "
                                 f"each part must be at least {MIN_PART:g}s.")
    words = c.caption_words
    first_words = [w for w in words if w["s"] < at] if words else None
    second_words = [w for w in words if w["s"] >= at] if words else None
    second_settings = copy.deepcopy(c.settings)
    if (second_settings.get("title") or {}).get("text"):
        second_settings["title"]["text"] = ""                     # a custom hook text belongs to the first part only
    second = _copy_clip(db, c, start=at, end=c.end, title=f"{c.title} (part 2)"[:300], settings=second_settings,
                        caption_words=second_words, preset_id=c.preset_id)
    for jid in db.scalars(select(m.Job.id).where(m.Job.ref_type == "clip", m.Job.ref_id == c.id, m.Job.status.in_(("queued", "running")))):
        queue.cancel(jid)                                          # a render of the old, longer clip is pointless now
    c.end, c.caption_words, c.qc, c.cover_time = at, first_words, None, None
    if not c.title.endswith("(part 1)"):
        c.title = f"{c.title} (part 1)"[:300]
    second.approval = "pending"
    c.approval = "pending"
    db.commit()
    for x in (c, second):
        clipsvc.enqueue_render(db, x, force=True, priority=2)
    return [clip_out(db, c), clip_out(db, second)]


@router.delete("/{cid}", status_code=204)
def delete_clip(cid: int, db: Session = Depends(get_db)):
    c = get_clip(db, cid)
    for jid in db.scalars(select(m.Job.id).where(m.Job.ref_type == "clip", m.Job.ref_id == cid, m.Job.status.in_(("queued", "running")))):
        queue.cancel(jid)
    cand = db.get(m.Candidate, c.candidate_id) if c.candidate_id else None
    if cand and cand.status == "generated":
        cand.status = "approved"
    db.delete(c)
    db.commit()
    get_storage().delete_prefix(f"clips/{cid}")


@router.post("/bulk")
def bulk(body: schemas.BulkClipIn, db: Session = Depends(get_db)):
    """Apply one action to selected clips, every clip of a source video, or every clip of a campaign."""
    q = select(m.Clip)
    if body.ids:
        q = q.where(m.Clip.id.in_(body.ids))
    elif body.video_id:
        q = q.where(m.Clip.video_id == body.video_id)
    elif body.campaign_id:
        q = q.where(m.Clip.campaign_id == body.campaign_id)
    else:
        raise HTTPException(422, "Provide ids, video_id or campaign_id.")
    clips = list(db.scalars(q))
    n = 0
    if body.action == "apply_preset":
        preset = db.get(m.Preset, body.preset_id) if body.preset_id else None
        if not preset:
            raise HTTPException(422, "preset_id is required.")
    for c in clips:
        if body.action == "approve":
            c.approval = "approved"
        elif body.action == "reject":
            c.approval = "rejected"
        elif body.action == "reset":
            c.approval = "pending"
        elif body.action == "apply_preset":
            camp = c.campaign
            new = resolve_settings(preset.settings)
            new["aspect"] = camp.aspect_ratio
            if body.keep_manual_crop:
                new["layout"]["manual"] = c.settings.get("layout", {}).get("manual", new["layout"]["manual"])
            if c.settings.get("title", {}).get("text"):
                new["title"]["text"] = c.settings["title"]["text"]
            c.settings, c.preset_id = new, preset.id
        elif body.action == "update_settings":
            if not body.settings:
                raise HTTPException(422, "settings is required.")
            try:
                c.settings = clipsvc.patch_settings(c, body.settings)
            except ValueError as ex:
                raise HTTPException(422, str(ex))
        elif body.action == "set_post_text":
            c.post_text = body.post_text or ""
        elif body.action == "regenerate_captions":
            c.caption_words = None
        elif body.action == "rerender":
            pass
        elif body.action == "delete":
            get_storage().delete_prefix(f"clips/{c.id}")
            cand = db.get(m.Candidate, c.candidate_id) if c.candidate_id else None
            if cand and cand.status == "generated":
                cand.status = "approved"
            db.delete(c)
        n += 1
    db.commit()
    if body.action in ("apply_preset", "update_settings", "regenerate_captions", "rerender"):
        for c in clips:
            active = db.scalar(select(m.Job.id).where(m.Job.ref_type == "clip", m.Job.ref_id == c.id, m.Job.status.in_(("queued", "running"))).limit(1))
            if not active and (body.action == "rerender" or c.status in ("ready", "failed", "cancelled")):
                clipsvc.enqueue_render(db, c, force=False, priority=2)
    return {"updated": n}
