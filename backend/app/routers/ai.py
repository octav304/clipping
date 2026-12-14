"""Transcript, analysis and candidate endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m, schemas
from ..db import get_db
from ..jobs.queue import queue
from ..services import clips as clipsvc
from ..services.analysis import llm as llmmod
from ..services.analysis.engine import get_weights
from ..services.analysis.scoring import DEFAULT_WEIGHTS, normalize_weights
from ..services.transcription.base import TranscriptionError, normalize_segments, rebuild_words_from_text
from ..services.transcription.providers import import_transcript
from .videos import get_video

router = APIRouter(tags=["ai"])


def _active_job(db: Session, video_id: int, type_: str) -> m.Job | None:
    return db.scalar(select(m.Job).where(m.Job.ref_type == "video", m.Job.ref_id == video_id, m.Job.type == type_,
                                         m.Job.status.in_(("queued", "running"))).order_by(m.Job.id.desc()).limit(1))


# ------------------------------------------------------------------ transcript
@router.get("/api/videos/{vid}/transcript", response_model=schemas.TranscriptOut)
def get_transcript(vid: int, db: Session = Depends(get_db)):
    get_video(db, vid)
    t = db.scalar(select(m.Transcript).where(m.Transcript.video_id == vid))
    if not t:
        raise HTTPException(404, "No transcript yet.")
    return t


@router.put("/api/videos/{vid}/transcript", response_model=schemas.TranscriptOut)
def edit_transcript(vid: int, body: schemas.TranscriptPatch, db: Session = Depends(get_db)):
    """Edit transcript text. Where the word count is unchanged the original word timings are kept."""
    get_video(db, vid)
    t = db.scalar(select(m.Transcript).where(m.Transcript.video_id == vid))
    if not t:
        raise HTTPException(404, "No transcript yet.")
    old = {s["id"]: s for s in t.segments}
    segs = []
    changed_structure = False
    for s in body.segments:
        prev = old.get(s.id) if s.id is not None else None
        words = [w.model_dump() for w in s.words] if s.words else []
        if prev and s.text.strip() != prev["text"].strip():
            words = rebuild_words_from_text(s.text, s.start, s.end, prev.get("words", []))
            if len(s.text.split()) != len(prev.get("words", [])):
                changed_structure = True
            words = [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in words]
        elif prev and not words:
            words = prev.get("words", [])
        segs.append({"start": s.start, "end": s.end, "text": s.text, "speaker": s.speaker,
                     "words": [{"w": w["w"], "s": w["s"] if "s" in w else w["start"], "e": w["e"] if "e" in w else w["end"]} for w in words]})
    t.segments = normalize_segments(segs)
    t.revision += 1
    if changed_structure:
        t.word_timing = "estimated" if t.word_timing == "estimated" else t.word_timing
    db.commit()
    return t


@router.post("/api/videos/{vid}/transcribe", response_model=schemas.JobOut)
def start_transcribe(vid: int, body: schemas.TranscribeIn = schemas.TranscribeIn(), db: Session = Depends(get_db)):
    v = get_video(db, vid)
    if v.import_status != "done":
        raise HTTPException(409, "The video is still importing or failed to import.")
    existing = _active_job(db, vid, "transcribe")
    if existing:
        return existing
    v.transcript_status = "queued"
    db.commit()
    return queue.enqueue(db, "transcribe", {"video_id": vid, **body.model_dump()}, campaign_id=v.campaign_id, ref_type="video",
                         ref_id=vid, label=f"Transcribe · {v.filename}", priority=1)


@router.post("/api/videos/{vid}/transcript/import", response_model=schemas.TranscriptOut)
async def import_transcript_file(vid: int, file: UploadFile = File(...), language: str | None = None, db: Session = Depends(get_db)):
    """Use an existing SRT / WebVTT / JSON transcript instead of running speech-to-text."""
    v = get_video(db, vid)
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    try:
        res = import_transcript(file.filename or "transcript.srt", raw, language)
    except (TranscriptionError, ValueError, KeyError) as e:
        raise HTTPException(422, f"Could not read that transcript: {e}")
    t = db.scalar(select(m.Transcript).where(m.Transcript.video_id == vid)) or m.Transcript(video_id=vid)
    t.language, t.provider, t.model, t.word_timing, t.segments = res.language, res.provider, res.model, res.word_timing, res.segments
    t.revision = (t.revision or 0) + 1
    db.add(t)
    v.transcript_status, v.language = "done", res.language
    db.commit()
    return t


# -------------------------------------------------------------------- analysis
@router.post("/api/videos/{vid}/analyze", response_model=list[schemas.JobOut])
def start_analyze(vid: int, body: schemas.AnalyzeIn = schemas.AnalyzeIn(), db: Session = Depends(get_db)):
    """One click: transcribe (only if there is no transcript yet) → analyse. Returns the jobs created."""
    v = get_video(db, vid)
    if v.import_status != "done":
        raise HTTPException(409, "The video is still importing or failed to import.")
    try:
        llmmod.resolve_name(body.llm_provider)
    except llmmod.LLMUnavailable as e:
        raise HTTPException(412, str(e))
    if _active_job(db, vid, "analyze"):
        raise HTTPException(409, "This video is already being analysed.")
    jobs: list[m.Job] = []
    dep = None
    has_t = db.scalar(select(m.Transcript.id).where(m.Transcript.video_id == vid))
    if not has_t:
        dep = _active_job(db, vid, "transcribe")
        if not dep:
            v.transcript_status = "queued"
            dep = queue.enqueue(db, "transcribe", {"video_id": vid, "language": body.language}, campaign_id=v.campaign_id,
                                ref_type="video", ref_id=vid, label=f"Transcribe · {v.filename}", priority=1)
        jobs.append(dep)
    v.analysis_status = "queued"
    db.commit()
    jobs.append(queue.enqueue(db, "analyze", {"video_id": vid, **body.model_dump()}, campaign_id=v.campaign_id, ref_type="video",
                              ref_id=vid, label=f"Find moments · {v.filename}", depends_on=dep.id if dep else None, priority=1))
    return jobs


@router.get("/api/analysis/weights")
def read_weights(db: Session = Depends(get_db)):
    return {"weights": get_weights(db), "defaults": normalize_weights(None), "raw_defaults": DEFAULT_WEIGHTS}


@router.put("/api/analysis/weights")
def write_weights(weights: dict[str, float], db: Session = Depends(get_db)):
    bad = [k for k in weights if k not in DEFAULT_WEIGHTS]
    if bad:
        raise HTTPException(422, f"Unknown weight(s): {', '.join(bad)}. Valid: {', '.join(DEFAULT_WEIGHTS)}")
    row = db.get(m.AppSetting, "analysis_weights") or m.AppSetting(key="analysis_weights")
    row.value = weights
    db.add(row)
    db.commit()
    return {"weights": normalize_weights(weights)}


# ------------------------------------------------------------------ candidates
@router.get("/api/candidates", response_model=list[schemas.CandidateOut])
def list_candidates(video_id: int | None = None, campaign_id: int | None = None, status: str | None = None, min_score: float | None = None,
                    category: str | None = None, sort: str = "score", db: Session = Depends(get_db)):
    q = select(m.Candidate)
    if video_id:
        q = q.where(m.Candidate.video_id == video_id)
    if campaign_id:
        q = q.where(m.Candidate.campaign_id == campaign_id)
    if status:
        q = q.where(m.Candidate.status.in_(status.split(",")))
    if min_score is not None:
        q = q.where(m.Candidate.score >= min_score)
    if category:
        q = q.where(m.Candidate.category == category)
    q = q.order_by(m.Candidate.start if sort == "time" else m.Candidate.score.desc())
    return list(db.scalars(q))


def _cand(db: Session, cid: int) -> m.Candidate:
    c = db.get(m.Candidate, cid)
    if not c:
        raise HTTPException(404, "Candidate not found")
    return c


@router.patch("/api/candidates/{cid}", response_model=schemas.CandidateOut)
def patch_candidate(cid: int, body: schemas.CandidatePatch, db: Session = Depends(get_db)):
    c = _cand(db, cid)
    d = body.model_dump(exclude_unset=True)
    if "start" in d or "end" in d:
        v = db.get(m.SourceVideo, c.video_id)
        s, e = d.get("start", c.start), d.get("end", c.end)
        if s < 0 or e <= s or (v.duration and e > v.duration + 0.05):
            raise HTTPException(422, "Invalid start/end for this video.")
        c.start, c.end = round(s, 3), round(e, 3)
        t = db.scalar(select(m.Transcript).where(m.Transcript.video_id == c.video_id))
        if t:
            from ..services.render.engine import caption_words_for_clip

            c.transcript_text = " ".join(w["w"] for w in caption_words_for_clip(t.segments, c.start, c.end))
        c.score_breakdown = {**(c.score_breakdown or {}), "edited_bounds": True}
    for k in ("title", "category", "status"):
        if k in d and d[k] is not None:
            setattr(c, k, d[k])
    db.commit()
    return c


MIN_MOMENT = 3.0
MAX_MOMENT = 600.0


@router.post("/api/videos/{vid}/moments", response_model=schemas.CandidateOut, status_code=201)
def create_manual_moment(vid: int, body: schemas.ManualMomentIn, db: Session = Depends(get_db)):
    """Add a moment by hand (the transcript's "make a moment from this selection")."""
    from ..services.render.engine import caption_words_for_clip

    v = get_video(db, vid)
    s, e = body.start, body.end
    if v.duration and e > v.duration + 0.05:
        raise HTTPException(422, f"The end ({e:.1f}s) is after the end of the video ({v.duration:.1f}s).")
    t = db.scalar(select(m.Transcript).where(m.Transcript.video_id == vid))
    if body.snap_to_words and t:
        # every word that overlaps the chosen range, even partly — the edges move outwards to include them whole
        touched = [w for seg in t.segments for w in seg.get("words", []) if w["s"] < e and w["e"] > s]
        if touched:
            s, e = min(s, min(w["s"] for w in touched)), max(e, max(w["e"] for w in touched))
            if v.duration:
                e = min(e, v.duration)
    s, e = round(s, 3), round(e, 3)
    if e - s < MIN_MOMENT:
        raise HTTPException(422, f"A moment must be at least {MIN_MOMENT:g} seconds long.")
    if e - s > MAX_MOMENT:
        raise HTTPException(422, f"A moment can be at most {MAX_MOMENT:g} seconds long.")
    text = " ".join(w["w"] for w in caption_words_for_clip(t.segments, s, e)) if t else ""
    title = (body.title or "").strip() or (" ".join(text.split()[:9]).rstrip(",;:") if text else f"Moment at {int(s) // 60}:{int(s) % 60:02d}")
    c = m.Candidate(video_id=vid, campaign_id=v.campaign_id, analysis_run=0, start=s, end=e, title=title, category=body.category or "other",
                    transcript_text=text, provider="manual", score=0, recommended=False,
                    score_breakdown={"manual": True, "note": "Picked by hand — not scored by the AI."},
                    status="approved" if body.approve else "pending")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@router.post("/api/candidates/bulk")
def bulk_candidates(body: schemas.BulkCandidateAction, db: Session = Depends(get_db)):
    q = select(m.Candidate).where(m.Candidate.status != "generated")
    if body.ids:
        q = q.where(m.Candidate.id.in_(body.ids))
    elif body.video_id:
        q = q.where(m.Candidate.video_id == body.video_id)
    elif body.campaign_id:
        q = q.where(m.Candidate.campaign_id == body.campaign_id)
    else:
        raise HTTPException(422, "Provide ids, video_id or campaign_id.")
    rows = list(db.scalars(q))
    n = 0
    for c in rows:
        if body.action == "approve":
            c.status = "approved"
        elif body.action == "reject":
            c.status = "rejected"
        elif body.action == "reset":
            c.status = "pending"
        elif body.action == "approve_recommended":
            if c.recommended and (body.min_score is None or c.score >= body.min_score):
                c.status = "approved"
            else:
                continue
        n += 1
    db.commit()
    return {"updated": n}


@router.post("/api/candidates/generate", response_model=list[schemas.ClipOut])
def generate_clips(body: schemas.GenerateIn, db: Session = Depends(get_db)):
    """Create one clip (and one render job) per approved candidate. The transcript/analysis is reused."""
    from ..serializers import clip_out

    q = select(m.Candidate).where(m.Candidate.status != "generated")
    if body.candidate_ids:
        q = q.where(m.Candidate.id.in_(body.candidate_ids))
    else:
        q = q.where(m.Candidate.status == "approved")
        if body.video_id:
            q = q.where(m.Candidate.video_id == body.video_id)
        elif body.campaign_id:
            q = q.where(m.Candidate.campaign_id == body.campaign_id)
    cands = list(db.scalars(q))
    if not cands:
        raise HTTPException(409, "No approved candidates to generate. Approve some moments first.")
    clips = clipsvc.create_clips(db, cands, body.preset_id, body.settings)
    return [clip_out(db, c, with_compliance=False) for c in clips]
