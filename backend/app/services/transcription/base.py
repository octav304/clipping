from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ...jobs.queue import JobContext


class TranscriptionError(RuntimeError):
    pass


@dataclass
class TranscriptResult:
    language: str | None
    segments: list[dict[str, Any]]
    provider: str
    model: str
    word_timing: str = "native"  # native | estimated
    notes: list[str] = field(default_factory=list)


class Provider(Protocol):
    name: str

    def available(self) -> tuple[bool, str]: ...
    def transcribe(self, audio: Path, *, language: str | None, duration: float, ctx: JobContext) -> TranscriptResult: ...


def clean_word(w: str) -> str:
    return w.strip()


def estimate_words(text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Spread words over a cue proportionally to their length. Only used for imported transcripts
    that have no word timing, and always flagged as `estimated`."""
    toks = text.split()
    if not toks:
        return []
    total = sum(len(t) + 1 for t in toks)
    span = max(end - start, 0.01)
    out, t = [], start
    for tok in toks:
        d = span * (len(tok) + 1) / total
        out.append({"w": tok, "s": round(t, 3), "e": round(t + d, 3)})
        t += d
    return out


def normalize_segments(segs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, s in enumerate(segs):
        words = [{"w": clean_word(w["w"]), "s": round(float(w["s"]), 3), "e": round(float(w["e"]), 3)}
                 for w in s.get("words", []) if clean_word(w.get("w", ""))]
        text = (s.get("text") or " ".join(w["w"] for w in words)).strip()
        if not text and not words:
            continue
        start = float(s.get("start", words[0]["s"] if words else 0))
        end = float(s.get("end", words[-1]["e"] if words else start))
        out.append({"id": i, "start": round(start, 3), "end": round(end, 3), "text": text,
                    "speaker": s.get("speaker"), "words": words})
    return out


def rebuild_words_from_text(text: str, start: float, end: float, old_words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """After a user edits segment text: keep original timings where the token count is unchanged,
    otherwise redistribute over the segment span (flagged by caller)."""
    toks = text.split()
    if len(toks) == len(old_words):
        return [{"w": t, "s": o["s"], "e": o["e"]} for t, o in zip(toks, old_words)]
    return estimate_words(text, start, end)


_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def parse_ts(s: str) -> float:
    m = _TS.search(s)
    if not m:
        raise ValueError(f"bad timestamp: {s!r}")
    h, mi, se, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(se) + int(ms.ljust(3, "0")) / 1000
