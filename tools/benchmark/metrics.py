"""Pure functions used to compare a model's picked moments with a reference (human labels, or Claude/OpenAI picks)."""
from __future__ import annotations

import statistics
from typing import Iterable

Interval = tuple[float, float]


def iou(a: Interval, b: Interval) -> float:
    inter = min(a[1], b[1]) - max(a[0], b[0])
    if inter <= 0:
        return 0.0
    return inter / ((a[1] - a[0]) + (b[1] - b[0]) - inter)


def match(picks: list[Interval], ref: list[Interval], thr: float = 0.3) -> list[tuple[int, int, float]]:
    """Greedy one-to-one matching of picks to reference moments by IoU ≥ thr. Returns (pick_idx, ref_idx, iou)."""
    pairs = sorted(((iou(p, r), i, j) for i, p in enumerate(picks) for j, r in enumerate(ref)), reverse=True)
    used_p, used_r, out = set(), set(), []
    for v, i, j in pairs:
        if v < thr:
            break
        if i in used_p or j in used_r:
            continue
        used_p.add(i)
        used_r.add(j)
        out.append((i, j, v))
    return out


def agreement(picks: list[Interval], ref: list[Interval], thr: float = 0.3) -> dict:
    """recall = share of reference moments the model also found; precision = share of its picks that are in the reference."""
    m = match(picks, ref, thr)
    return {"recall": len(m) / len(ref) if ref else None, "precision": len(m) / len(picks) if picks else None,
            "mean_iou": statistics.mean(v for *_, v in m) if m else 0.0, "matched": len(m), "picks": len(picks), "reference": len(ref)}


def jaccard(a: Iterable[int], b: Iterable[int]) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def score_spread(scores: list[float]) -> dict:
    """A model that gives every moment ~90 is not discriminating; these numbers make that visible."""
    if not scores:
        return {"n": 0}
    return {"n": len(scores), "mean": round(statistics.mean(scores), 1), "stdev": round(statistics.pstdev(scores), 1),
            "share_ge_85": round(sum(s >= 85 for s in scores) / len(scores), 2)}


CONTINUATION = {"and", "but", "so", "because", "then", "or", "which", "și", "si", "dar", "deci", "însă", "insa", "pentru", "că", "care", "iar", "sau"}


def boundary_quality(texts: list[str]) -> dict:
    """Share of picks that start on a continuation word or do not end a sentence."""
    if not texts:
        return {"n": 0}
    bad_start = sum(1 for t in texts if t.split() and t.split()[0].lower().strip(",.") in CONTINUATION)
    bad_end = sum(1 for t in texts if t.strip() and t.strip()[-1] not in ".!?…\"”")
    return {"n": len(texts), "starts_mid_thought": round(bad_start / len(texts), 2), "ends_mid_sentence": round(bad_end / len(texts), 2)}


def pool(per_transcript: list[dict]) -> dict:
    """Macro-average agreement over transcripts that had a reference."""
    rows = [x for x in per_transcript if x.get("recall") is not None]
    if not rows:
        return {"transcripts": 0}
    return {"transcripts": len(rows), "recall": round(statistics.mean(x["recall"] for x in rows), 3),
            "precision": round(statistics.mean(x["precision"] for x in rows if x["precision"] is not None), 3) if any(x["precision"] is not None for x in rows) else None,
            "mean_iou": round(statistics.mean(x["mean_iou"] for x in rows), 3)}
