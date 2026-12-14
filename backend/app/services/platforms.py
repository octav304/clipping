"""Encoding profiles for exports. They only choose encoder settings — platform rules (length, content) are a campaign matter
and are checked by the compliance checker, not hard-coded here because they change."""
from __future__ import annotations

PROFILES: dict[str, dict] = {
    "upload": {"label": "Upload (TikTok / Reels / Shorts)",
               "description": "1080p, 30 fps, H.264, AAC 128k — what every short-video platform accepts and re-encodes.",
               "settings": {"resolution": 1080, "fps": 30, "codec": "h264", "crf": 21, "audio_bitrate": "128k"}},
    "high_quality": {"label": "High quality",
                     "description": "1080p, H.264, low compression. Bigger files; best when the platform re-encodes heavily.",
                     "settings": {"resolution": 1080, "fps": 30, "codec": "h264", "crf": 17, "audio_bitrate": "192k"}},
    "small_file": {"label": "Small file (review / chat)",
                   "description": "720p, 30 fps, stronger compression, for sharing drafts quickly.",
                   "settings": {"resolution": 720, "fps": 30, "codec": "h264", "crf": 27, "audio_bitrate": "96k"}},
}


def resolve(profile: str | None, explicit: dict) -> dict:
    """Profile values first, explicit user settings on top."""
    base = dict(PROFILES[profile]["settings"]) if profile else {}
    base.update({k: v for k, v in explicit.items() if v is not None})
    return base
