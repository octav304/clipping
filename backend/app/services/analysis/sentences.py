"""Turn a word-timed transcript into sentence units. Clips are cut on these boundaries so they never
start or end in the middle of a sentence."""
from __future__ import annotations

from typing import Any

END_PUNCT = (".", "?", "!", "…", "。", "?”", "!”", ".”", '."', '?"', '!"')
MAX_WORDS = 45
GAP_BREAK = 0.9


def build_sentences(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    for seg in segments:
        for w in seg.get("words", []):
            words.append({**w, "speaker": seg.get("speaker")})
    sents: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []

    def flush():
        if cur:
            sents.append({
                "i": len(sents), "start": cur[0]["s"], "end": cur[-1]["e"],
                "text": " ".join(x["w"] for x in cur), "n_words": len(cur), "speaker": cur[0].get("speaker"),
                "words": list(cur),
            })
            cur.clear()

    for k, w in enumerate(words):
        cur.append(w)
        nxt = words[k + 1] if k + 1 < len(words) else None
        gap = (nxt["s"] - w["e"]) if nxt else 99
        ends = w["w"].endswith(END_PUNCT)
        long_ = len(cur) >= MAX_WORDS and (w["w"].endswith((",", ";", ":")) or gap > 0.35)
        spk_change = nxt is not None and nxt.get("speaker") != w.get("speaker")
        if ends or gap >= GAP_BREAK or long_ or spk_change or nxt is None:
            flush()
    return sents


def range_text(sents: list[dict[str, Any]], a: int, b: int) -> str:
    return " ".join(s["text"] for s in sents[a:b + 1])


def silence_ratio(sents: list[dict[str, Any]], a: int, b: int, thresh: float = 0.8) -> float:
    dur = sents[b]["end"] - sents[a]["start"]
    if dur <= 0:
        return 0.0
    gaps = 0.0
    for k in range(a, b):
        g = sents[k + 1]["start"] - sents[k]["end"]
        if g > thresh:
            gaps += g
    for s in sents[a:b + 1]:
        ws = s["words"]
        for x, y in zip(ws, ws[1:]):
            g = y["s"] - x["e"]
            if g > thresh:
                gaps += g
    return min(1.0, gaps / dur)
