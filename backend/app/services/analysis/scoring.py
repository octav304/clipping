"""Explainable 0-100 scoring. The LLM only supplies sub-scores; the weighting, penalties and ranking
are deterministic local code so the result can be inspected and re-weighted."""
from __future__ import annotations

from typing import Any

DEFAULT_WEIGHTS = {"hook": 22.0, "standalone": 22.0, "interest": 18.0, "story": 14.0, "value": 12.0, "emotion": 12.0}

CONTINUATION_STARTS = {
    "and", "but", "so", "because", "also", "then", "or", "which", "that", "anyway",
    "și", "si", "dar", "deci", "însă", "insa", "pentru", "că", "ca", "care", "iar", "sau", "atunci", "totuși", "totusi",
}


def normalize_weights(w: dict[str, float] | None) -> dict[str, float]:
    out = dict(DEFAULT_WEIGHTS)
    for k, v in (w or {}).items():
        if k in out and v is not None and v >= 0:
            out[k] = float(v)
    total = sum(out.values()) or 1.0
    return {k: v / total for k, v in out.items()}


def clamp(x: Any, lo=0.0, hi=100.0) -> float:
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return 0.0


def score_candidate(sub: dict[str, float], weights: dict[str, float], *, duration: float, preferred: float,
                    silence_ratio: float, words_per_sec: float, first_word: str) -> tuple[float, dict[str, Any]]:
    standalone = (clamp(sub.get("context")) + clamp(sub.get("standalone"))) / 2
    dims = {"hook": clamp(sub.get("hook")), "standalone": standalone, "interest": clamp(sub.get("interest")),
            "story": clamp(sub.get("story")), "value": clamp(sub.get("value"))}
    if sub.get("emotion") is not None:  # providers that cannot judge emotion (rule-based) simply don't score it — never a made-up number
        dims["emotion"] = clamp(sub.get("emotion"))
    w = normalize_weights(weights)
    used = sum(w[k] for k in dims) or 1.0
    w = {k: (w[k] / used if k in dims else 0.0) for k in w}
    base = sum(dims[k] * w[k] for k in dims)
    penalties: dict[str, float] = {}
    if silence_ratio > 0.15:
        penalties["silence"] = round(min(12.0, (silence_ratio - 0.15) * 60), 1)
    if words_per_sec < 1.3:
        penalties["slow_speech"] = round(min(8.0, (1.3 - words_per_sec) * 10), 1)
    if first_word.lower().strip(",.") in CONTINUATION_STARTS:
        penalties["starts_mid_thought"] = 6.0
    if preferred > 0:
        off = abs(duration - preferred) / preferred
        if off > 0.35:
            penalties["off_preferred_duration"] = round(min(6.0, (off - 0.35) * 10), 1)
    total = max(0.0, base - sum(penalties.values()))
    return round(total, 1), {"dimensions": {k: round(v, 1) for k, v in dims.items()},
                             "weights": {k: round(v, 3) for k, v in w.items()},
                             "base": round(base, 1), "penalties": penalties}
