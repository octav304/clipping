"""Second pass: a listwise re-ranking of the best candidates.

First-pass sub-scores are produced independently per moment, so a model can be generous with every one of them. The second pass
shows the *finalists side by side* and asks only for an order. The order is turned into a small, ZERO-SUM score adjustment
(the best finalist gains what the worst loses), so it re-orders candidates without inflating the overall level of scores.
If the model's answer is unusable the pass is skipped and the result says so."""
from __future__ import annotations

from typing import Any

from . import llm as llmmod

MAX_ADJUST = 8.0   # points; the best finalist gets +8, the worst −8, the middle ≈0
MIN_FINALISTS = 4  # a ranking of fewer than this carries no information

SYSTEM = """You are a senior short-form video editor choosing which clips to publish.
You will see several finalist clips from the same long recording. Rank them from BEST to WORST as standalone short videos.
Judge: a hook in the first sentence, a story or argument with a payoff, emotional impact, understandable without the rest of the recording, and how likely a viewer is to keep watching.
Use every id exactly once. Do not reward length for its own sake. Reply only with the JSON."""

SCHEMA = {
    "type": "object",
    "properties": {
        "ranking": {"type": "array", "items": {"type": "integer"}, "description": "clip ids, best first"},
        "notes": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "integer"}, "note": {"type": "string"}},
                                              "required": ["id", "note"]}, "description": "one short reason for the top 3 and the bottom 2"},
    },
    "required": ["ranking"],
}


def _excerpt(text: str, head: int = 70, tail: int = 25) -> str:
    w = text.split()
    return text if len(w) <= head + tail + 5 else " ".join(w[:head]) + " […] " + " ".join(w[-tail:])


def pick_finalists(items: list[dict], target: int, cap: int = 14) -> list[dict]:
    n = min(len(items), max(target * 2, 8), cap)
    return items[:n]


def apply_ranking(finalists: list[dict], ranking: list[int], notes: dict[int, str] | None = None) -> dict:
    """Adjust `item['score']` in place from a ranking of finalist indexes. Returns a report (also used in tests)."""
    k = len(finalists)
    valid = [r for r in dict.fromkeys(ranking) if isinstance(r, int) and 0 <= r < k]
    if k < MIN_FINALISTS:
        return {"status": "skipped", "reason": f"only {k} finalists"}
    if len(valid) < 0.8 * k:
        return {"status": "skipped", "reason": f"the model ranked {len(valid)} of {k} finalists"}
    pos = {idx: i for i, idx in enumerate(valid)}
    mid = (len(valid) - 1) / 2  # ids the model forgot are placed in the middle: no bonus, no penalty
    raw = {i: pos.get(i, mid) for i in range(k)}
    # zero-sum: centre the adjustments exactly, then scale so the best finalist gets +MAX_ADJUST
    m = sum(raw.values()) / k
    span = max(abs(v - m) for v in raw.values()) or 1.0
    for i, it in enumerate(finalists):
        adj = round(-(raw[i] - m) / span * MAX_ADJUST, 1)
        before = it["score"]
        it["score"] = round(max(0.0, min(100.0, before + adj)), 1)
        it["breakdown"]["second_pass"] = {"rank": int(raw[i]) + 1 if i in pos else None, "of": k, "adjustment": round(it["score"] - before, 1),
                                          "note": (notes or {}).get(i, "")}
    return {"status": "applied", "ranked": len(valid), "finalists": k}


def run(model, finalists: list[dict], lang: str | None) -> dict:
    if len(finalists) < MIN_FINALISTS:
        return apply_ranking(finalists, [])
    blocks = [f"[{i}] ({it['end'] - it['start']:.0f}s) {it['title']}\n{_excerpt(it['text'])}" for i, it in enumerate(finalists)]
    user = f"Transcript language: {lang or 'unknown'}.\nFinalist clips (ids 0–{len(finalists) - 1}):\n\n" + "\n\n".join(blocks)
    try:
        res = model.complete_json(SYSTEM, user, "submit_ranking", "Submit the ranking.", SCHEMA)
    except llmmod.LLMUnavailable as e:
        return {"status": "skipped", "reason": f"the ranking request failed: {e}"}
    notes = {}
    for n in res.get("notes") or []:
        try:
            notes[int(n["id"])] = str(n["note"])[:200]
        except (KeyError, TypeError, ValueError):
            pass
    ranking = []
    for r in res.get("ranking") or []:
        try:
            ranking.append(int(r))
        except (TypeError, ValueError):
            pass
    return apply_ranking(finalists, ranking, notes)
