from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any


def slugify(text: str, fallback: str = "x") -> str:
    """ASCII slug that keeps Romanian text readable (ș→s, ț→t, ă→a ...)."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return t or fallback


def deep_merge(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def clip_filename(campaign_name: str, creator: str, number: int, ext: str = "mp4") -> str:
    parts = [slugify(campaign_name, "campaign")]
    if creator:
        parts.append(slugify(creator, "creator"))
    return f"{'_'.join(parts)}_clip_{number:03d}.{ext}"


def fmt_hms(sec: float) -> str:
    sec = max(0, int(round(sec)))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
