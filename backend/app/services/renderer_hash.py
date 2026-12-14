"""Stable hash of everything that affects a clip's rendered pixels/audio.

If the hash of the current clip equals the hash stored after the last successful render, the clip
does not need re-rendering (no unnecessary reprocessing).
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from .. import models as m


def clip_hash(db: Session, c: m.Clip) -> str:
    t = db.query(m.Transcript).filter(m.Transcript.video_id == c.video_id).first()
    payload = {
        "v": c.video_id,
        "start": round(c.start, 3),
        "end": round(c.end, 3),
        "settings": c.settings,
        "words": c.caption_words,
        "title": c.title if (c.settings.get("title", {}).get("enabled") and not c.settings["title"].get("text")) else None,
        "rev": t.revision if (t and c.caption_words is None) else None,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
