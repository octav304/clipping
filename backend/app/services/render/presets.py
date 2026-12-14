"""Edit settings schema, caption presets and built-in editing presets.

A clip stores a *fully resolved* settings dict (DEFAULT_SETTINGS <- preset <- user edits) so a
later change to a preset never silently alters clips that were already reviewed.
"""
from __future__ import annotations

from typing import Any

from ...utils import deep_merge

DEFAULT_SETTINGS: dict[str, Any] = {
    "aspect": "9:16",
    "layout": {
        "mode": "auto",          # auto | fill | blur | split
        "track": True,           # follow the speaker (fill mode)
        "zoom": 0.0,             # 0..0.15 slow push-in over the clip
        "blur_strength": 28,
        "split_background": "blur",  # blur | black
        "manual": {"center_x": None, "left_x": None, "right_x": None},  # 0..1 overrides (None = auto)
    },
    "captions": {
        "enabled": True,
        "preset": "clean",
        "font": "Inter",
        "weight": "bold",        # regular | semibold | bold | extrabold | black
        "size": 62,              # px at 1080 output width
        "position_y": 0.74,      # 0 top .. 1 bottom (vertical centre of the caption block)
        "max_words": 5,
        "max_lines": 2,
        "uppercase": False,
        "primary_color": "#FFFFFF",
        "highlight_color": "#FACC15",
        "outline_color": "#000000",
        "outline_width": 4,
        "shadow": 0,
        "box": False,
        "box_opacity": 0.55,
        "animation": "none",     # none | word (word-by-word highlight) | pop
        "keyword_emphasis": False,
    },
    "title": {
        "enabled": False,
        "text": "",              # empty = use clip title
        "duration": 3.0,
        "position_y": 0.14,
        "size": 56,
        "color": "#FFFFFF",
        "box": True,
    },
    "audio": {
        "normalize": True,
        "target_lufs": -16.0,
        "denoise": False,
        "remove_silence": False,
        "silence_min": 1.0,      # only pauses longer than this are shortened
        "silence_keep": 0.35,    # ...down to this much
        "remove_fillers": False,
    },
    "branding": {
        "logo": {
            "enabled": False,
            "asset_id": None,        # id of an uploaded logo asset
            "position": "top_right",  # top_left | top_right | bottom_left | bottom_right | center
            "size": 0.16,            # logo width as a fraction of the output width
            "opacity": 0.9,
            "margin": 0.04,          # fraction of the output width
            "show": "always",        # always | first (only during the first `seconds`)
            "seconds": 3.0,
        },
        "progress_bar": {
            "enabled": False,
            "color": "#FACC15",
            "height": 8,             # px at 1080 output width
            "position": "bottom",    # bottom | top
            "opacity": 0.95,
        },
    },
    "music": {
        "enabled": False,
        "asset_id": None,            # id of an uploaded music asset (looped if shorter than the clip)
        "level_db": -18.0,           # music loudness relative to the speech target (more negative = quieter)
        "duck": True,                # lower the music while someone is speaking
        "duck_db": 8.0,              # how much to lower it (dB), 0..20
        "fade_in": 0.5,
        "fade_out": 1.5,
    },
    "encode": {
        "resolution": 1080,      # short side
        "fps": 30,               # 0 = keep source
        "codec": "h264",         # h264 | h265 | vp9
        "crf": 20,
        "preset": "veryfast",
        "audio_bitrate": "192k",
    },
}

CAPTION_PRESETS: dict[str, dict[str, Any]] = {
    "clean": {"preset": "clean", "weight": "bold", "size": 60, "position_y": 0.74, "max_words": 5, "uppercase": False,
              "outline_width": 4, "shadow": 0, "box": False, "animation": "none", "keyword_emphasis": False},
    "bold": {"preset": "bold", "weight": "black", "size": 84, "position_y": 0.70, "max_words": 3, "uppercase": True,
             "outline_width": 7, "shadow": 2, "box": False, "animation": "none", "keyword_emphasis": True},
    "podcast": {"preset": "podcast", "weight": "semibold", "size": 54, "position_y": 0.80, "max_words": 6, "uppercase": False,
                "outline_width": 0, "shadow": 0, "box": True, "box_opacity": 0.55, "animation": "none", "keyword_emphasis": False},
    "minimal": {"preset": "minimal", "weight": "regular", "size": 44, "position_y": 0.86, "max_words": 7, "uppercase": False,
                "outline_width": 2, "shadow": 1, "box": False, "animation": "none", "keyword_emphasis": False},
    "viral": {"preset": "viral", "weight": "black", "size": 92, "position_y": 0.62, "max_words": 3, "uppercase": True,
              "outline_width": 8, "shadow": 2, "box": False, "animation": "word", "keyword_emphasis": False,
              "highlight_color": "#FFE14D"},
}

BUILTIN_PRESETS: list[dict[str, Any]] = [
    {"key": "basic", "name": "Basic", "description": "9:16, simple captions, automatic reframing, no effects.",
     "settings": {"layout": {"mode": "auto", "zoom": 0.0}, "captions": CAPTION_PRESETS["clean"], "title": {"enabled": False}}},
    {"key": "tiktok", "name": "TikTok", "description": "Bold captions with keyword emphasis, subtle zoom and a short hook title.",
     "settings": {"layout": {"mode": "auto", "zoom": 0.06}, "captions": CAPTION_PRESETS["bold"], "title": {"enabled": True}}},
    {"key": "podcast", "name": "Podcast", "description": "Speaker tracking, clean captions, natural colours, minimal effects.",
     "settings": {"layout": {"mode": "auto", "track": True, "zoom": 0.0}, "captions": CAPTION_PRESETS["podcast"], "title": {"enabled": False}}},
    {"key": "split_screen", "name": "Split screen", "description": "Two-person stacked layout with adjustable speaker positions and captions.",
     "settings": {"layout": {"mode": "split", "split_background": "black"}, "captions": CAPTION_PRESETS["clean"], "title": {"enabled": False}}},
    {"key": "minimal", "name": "Minimal", "description": "Simple framing, understated subtitles, no transitions.",
     "settings": {"layout": {"mode": "fill", "track": False, "zoom": 0.0}, "captions": CAPTION_PRESETS["minimal"], "title": {"enabled": False}}},
]

# Output aspect ratios the UI offers.
ASPECTS = ["9:16", "1:1", "4:5", "16:9"]


def resolve_settings(preset_settings: dict | None = None, overrides: dict | None = None) -> dict[str, Any]:
    s = deep_merge(DEFAULT_SETTINGS, preset_settings or {})
    return deep_merge(s, overrides or {})


def apply_caption_preset(settings: dict[str, Any], preset_key: str) -> dict[str, Any]:
    if preset_key not in CAPTION_PRESETS:
        raise ValueError(f"Unknown caption preset '{preset_key}'. Available: {', '.join(CAPTION_PRESETS)}")
    settings = deep_merge(settings, {"captions": {**CAPTION_PRESETS[preset_key]}})
    return settings
