"""Handlers: transcribe, analyze, autopilot_select."""
from __future__ import annotations

import shutil

from ..config import get_settings
from ..db import SessionLocal
from ..models import Candidate, SourceVideo, Transcript
from ..services import media
from ..services.transcription import registry
from ..services.transcription.providers import assign_speakers
from ..storage import get_storage
from .queue import JobContext, queue

S = get_settings()


def transcribe(ctx: JobContext) -> dict:
    video_id = ctx.payload["video_id"]
    language = ctx.payload.get("language")
    force = ctx.payload.get("force", False)
    storage = get_storage()
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        if not v or not v.storage_key:
            raise RuntimeError("Source video missing")
        if v.transcript and not force:
            ctx.log("transcript already exists — reusing it (use force to redo)")
            v.transcript_status = "done"
            db.commit()
            return {"reused": True}
        if not v.has_audio:
            raise RuntimeError("This video has no audio track, so it cannot be transcribed.")
        src, duration = storage.local_path(v.storage_key), v.duration or 0
        v.transcript_status = "running"
        v.error = None
        db.commit()
    provider = registry.get_provider(ctx.payload.get("provider"))
    ok, why = provider.available()
    if not ok:
        raise RuntimeError(f"Transcription provider '{provider.name}' is not usable: {why}")
    tmp = S.tmp_dir / f"job{ctx.job_id}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        wav = tmp / "audio.wav"
        ctx.progress(0.0, "Extracting audio", force=True)
        media.extract_audio_wav(src, wav, ctx=ctx, duration=duration)
        res = provider.transcribe(wav, language=language, duration=duration, ctx=ctx)
        if not res.segments:
            raise RuntimeError("No speech was detected in this video.")
        try:
            if assign_speakers(wav, res.segments):
                ctx.log("speakers assigned (pyannote)")
        except Exception as e:  # noqa: BLE001  (optional feature, never fatal)
            ctx.log(f"diarization skipped: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        t = v.transcript or Transcript(video_id=video_id)
        t.language, t.provider, t.model, t.word_timing = res.language, res.provider, res.model, res.word_timing
        t.segments = res.segments
        t.revision = (t.revision or 0) + 1
        db.add(t)
        v.transcript_status, v.language = "done", res.language
        db.commit()
    ctx.log(f"{len(res.segments)} segments, language={res.language}")
    return {"segments": len(res.segments), "language": res.language}


def transcribe_failed(db, job, error: str) -> None:
    v = db.get(SourceVideo, job.payload.get("video_id"))
    if v:
        v.transcript_status = "failed"
        v.error = error if error != "cancelled" else "Transcription cancelled"


def analyze(ctx: JobContext) -> dict:
    from ..services.analysis.engine import run_analysis

    video_id = ctx.payload["video_id"]
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        if not v:
            raise RuntimeError("Source video missing")
        v.analysis_status = "running"
        v.error = None
        db.commit()
    return run_analysis(ctx)


def analyze_failed(db, job, error: str) -> None:
    v = db.get(SourceVideo, job.payload.get("video_id"))
    if v:
        v.analysis_status = "failed"
        v.error = error if error != "cancelled" else "Analysis cancelled"


def autopilot_select(ctx: JobContext) -> dict:
    """Final step of Autopilot: approve the best moments of one video and (optionally) queue their renders.

    Only candidates the analysis produced for this video and that nobody has touched (status 'pending') are considered, so
    moments you rejected earlier stay rejected and clips that already exist are never duplicated.
    """
    from sqlalchemy import select

    from ..services import clips as clipsvc

    p = ctx.payload
    video_id = p["video_id"]
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        if not v:
            raise RuntimeError("Source video missing")
        taken = [(c.start, c.end) for c in db.scalars(select(Candidate).where(Candidate.video_id == video_id,
                                                                                Candidate.status.in_(("approved", "generated"))))]
        pending = list(db.scalars(select(Candidate).where(Candidate.video_id == video_id, Candidate.status == "pending")))
        if not pending:
            raise RuntimeError("The analysis found no usable moments in this video (check the transcript and the duration limits).")
        pool = [c for c in pending if c.recommended and c.score >= p.get("min_score", 0)]
        pool.sort(key=lambda c: -c.score)
        limit = p.get("max_clips_per_video")
        chosen: list[Candidate] = []
        for c in pool:
            if limit and len(chosen) >= limit:
                break
            if any(c.start < e and s < c.end for s, e in taken):  # overlaps something already approved/generated
                continue
            chosen.append(c)
            taken.append((c.start, c.end))
        if not chosen:
            raise RuntimeError(f"{len(pending)} moments were found but none reached the minimum score ({p.get('min_score', 0):g}) "
                               "or all overlap clips you already have.")
        for c in chosen:
            c.status = "approved"
        db.commit()
        ctx.log(f"approved {len(chosen)} of {len(pending)} candidate moments")
        clip_ids: list[int] = []
        if p.get("generate", True):
            made = clipsvc.create_clips(db, chosen, p.get("preset_id"), p.get("settings"))
            clip_ids = [c.id for c in made]
            ctx.log(f"queued {len(clip_ids)} render jobs")
        return {"approved": len(chosen), "clips": clip_ids, "considered": len(pending)}


def register() -> None:
    queue.register("transcribe", transcribe, transcribe_failed)
    queue.register("analyze", analyze, analyze_failed)
    queue.register("autopilot_select", autopilot_select)
