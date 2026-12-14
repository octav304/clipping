"""Clip creation / editing helpers shared by routers and jobs."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..jobs.queue import queue
from ..utils import deep_merge
from .render.engine import caption_words_for_clip
from .render.presets import apply_caption_preset, resolve_settings


def default_post_text(campaign: m.Campaign, title: str) -> str:
    tags = " ".join(campaign.mentions or []) + (" " if campaign.mentions and campaign.hashtags else "") + " ".join(campaign.hashtags or [])
    return (title.strip() + ("\n\n" + tags.strip() if tags.strip() else "")).strip()


def next_number(db: Session, campaign_id: int) -> int:
    return (db.scalar(select(func.max(m.Clip.number)).where(m.Clip.campaign_id == campaign_id)) or 0) + 1


def preset_for(db: Session, campaign: m.Campaign, preset_id: int | None) -> m.Preset | None:
    pid = preset_id or campaign.preset_id
    return db.get(m.Preset, pid) if pid else None


def settings_for(campaign: m.Campaign, preset: m.Preset | None, overrides: dict | None = None) -> dict[str, Any]:
    s = resolve_settings(preset.settings if preset else None, overrides)
    s["aspect"] = campaign.aspect_ratio
    return s


def enqueue_render(db: Session, clip: m.Clip, *, force: bool = False, priority: int = 0):
    clip.status = "queued"
    clip.error = None
    db.commit()
    return queue.enqueue(db, "render_clip", {"clip_id": clip.id, "force": force}, campaign_id=clip.campaign_id, ref_type="clip",
                         ref_id=clip.id, label=f"Render clip #{clip.number:03d} · {clip.title[:50]}", priority=priority)


def create_clips(db: Session, candidates: list[m.Candidate], preset_id: int | None = None, overrides: dict | None = None) -> list[m.Clip]:
    out: list[m.Clip] = []
    by_campaign: dict[int, m.Campaign] = {}
    for cand in sorted(candidates, key=lambda c: (c.campaign_id, c.video_id, c.start)):
        camp = by_campaign.get(cand.campaign_id) or db.get(m.Campaign, cand.campaign_id)
        by_campaign[camp.id] = camp
        preset = preset_for(db, camp, preset_id)
        clip = m.Clip(
            campaign_id=camp.id, video_id=cand.video_id, candidate_id=cand.id, number=next_number(db, camp.id),
            title=cand.title, category=cand.category, score=cand.score, start=cand.start, end=cand.end,
            preset_id=preset.id if preset else None, settings=settings_for(camp, preset, overrides),
            post_text=default_post_text(camp, cand.title),
        )
        db.add(clip)
        cand.status = "generated"
        db.commit()
        db.refresh(clip)
        out.append(clip)
    for c in out:
        enqueue_render(db, c, priority=0)
    return out


def patch_settings(clip: m.Clip, patch: dict[str, Any]) -> dict[str, Any]:
    old = clip.settings
    new_key = (patch.get("captions") or {}).get("preset")
    base = apply_caption_preset(old, new_key) if new_key and new_key != old.get("captions", {}).get("preset") else old
    return deep_merge(base, patch)


def effective_caption_words(db: Session, clip: m.Clip) -> list[dict[str, Any]]:
    if clip.caption_words is not None:
        return clip.caption_words
    t = db.scalar(select(m.Transcript).where(m.Transcript.video_id == clip.video_id))
    return caption_words_for_clip(t.segments, clip.start, clip.end) if t else []
