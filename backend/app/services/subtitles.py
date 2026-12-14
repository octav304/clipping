"""Subtitle sidecar files (SRT / WebVTT) built from the words *as rendered* — after silence/filler cuts — so they line up
with the exported video."""
from __future__ import annotations

import copy
import re
from typing import Any

from sqlalchemy.orm import Session

from .. import models as m
from .clips import effective_caption_words
from .render import engine
from .render.presets import resolve_settings

_END = re.compile(r"[.!?…]+[\"')\]]*$")


def output_words(db: Session, clip: m.Clip, video_duration: float | None = None) -> list[dict[str, Any]]:
    """Caption words of a clip on the OUTPUT timeline (0 = first frame of the exported clip)."""
    st = resolve_settings(copy.deepcopy(clip.settings or {}))
    end = min(clip.end, video_duration) if video_duration else clip.end
    clip_len = max(0.0, end - clip.start)
    words = engine.prepare_words(effective_caption_words(db, clip), clip.start, clip_len, st["captions"])
    keep = engine.plan_cuts(words, clip_len, st["audio"])
    return engine.remap_words(words, keep)


def wrap_lines(text: str, max_chars: int = 42) -> str:
    """At most two lines, split where the longer line is shortest (balanced)."""
    if len(text) <= max_chars:
        return text
    toks = text.split()
    best, best_cost = None, 10**9
    for i in range(1, len(toks)):
        a, b = " ".join(toks[:i]), " ".join(toks[i:])
        cost = max(len(a), len(b))
        if cost < best_cost:
            best, best_cost = (a, b), cost
    return "\n".join(best) if best else text


def build_cues(words: list[dict[str, Any]], *, max_chars: int = 42, max_dur: float = 5.0, pause: float = 0.8,
               min_dur: float = 0.8) -> list[dict[str, Any]]:
    """Group words into readable cues: ≤2 lines of ≤max_chars, break at sentence ends and pauses, never overlap."""
    cues: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for w in words:
        text = (w.get("w") or "").strip()
        if not text:
            continue
        if cur:
            joined = " ".join(x["w"] for x in cur) + " " + text
            too_long = len(joined) > max_chars * 2
            too_slow = w["e"] - cur[0]["s"] > max_dur
            gap = w["s"] - cur[-1]["e"] > pause
            if too_long or too_slow or gap:
                cues.append(cur)
                cur = []
        cur.append({**w, "w": text})
        if _END.search(text):
            cues.append(cur)
            cur = []
    if cur:
        cues.append(cur)
    # never leave a one/two-word orphan ("lost.") from a sentence that was only split because it ran long
    merged: list[list[dict[str, Any]]] = []
    for c in cues:
        if merged and len(c) <= 2 and not _END.search(merged[-1][-1]["w"]) and c[0]["s"] - merged[-1][-1]["e"] <= pause \
                and len(" ".join(x["w"] for x in merged[-1] + c)) <= max_chars * 2:
            merged[-1] = merged[-1] + c
        else:
            merged.append(c)
    cues = merged
    out = []
    for i, c in enumerate(cues):
        start, end = c[0]["s"], c[-1]["e"]
        nxt = cues[i + 1][0]["s"] if i + 1 < len(cues) else None
        if end - start < min_dur:                      # keep very short cues on screen long enough to read
            end = start + min_dur
            if nxt is not None:
                end = min(end, max(nxt - 0.04, c[-1]["e"]))
        out.append({"start": round(start, 3), "end": round(end, 3), "text": wrap_lines(" ".join(x["w"] for x in c), max_chars)})
    return out


def _ts(t: float, sep: str) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, r = divmod(ms, 3_600_000)
    mi, r = divmod(r, 60_000)
    s, ms = divmod(r, 1000)
    return f"{h:02d}:{mi:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[dict[str, Any]]) -> str:
    return "".join(f"{i}\n{_ts(c['start'], ',')} --> {_ts(c['end'], ',')}\n{c['text']}\n\n" for i, c in enumerate(cues, 1))


def to_vtt(cues: list[dict[str, Any]]) -> str:
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    return "WEBVTT\n\n" + "".join(f"{_ts(c['start'], '.')} --> {_ts(c['end'], '.')}\n{esc(c['text'])}\n\n" for c in cues)
