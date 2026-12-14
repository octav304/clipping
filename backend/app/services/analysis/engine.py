"""Moment detection: transcript → sentence windows → LLM candidates (sentence ranges) → validation →
local scoring → dedupe → ranking. The transcript is read once from the DB and reused (never re-transcribed)."""
from __future__ import annotations

import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy import delete, select

from ...config import get_settings
from ...db import SessionLocal
from ...jobs.queue import JobContext
from ...models import AppSetting, Campaign, Candidate, SourceVideo, Transcript
from . import llm as llmmod, rerank, rules, scoring
from .sentences import build_sentences, range_text, silence_ratio

S = get_settings()
CATEGORIES = ["story", "advice", "humor", "opinion", "fact", "emotional", "question", "conclusion", "other"]

SYSTEM = """You are an expert short-form video editor who finds the best self-contained moments in long recordings (podcasts, interviews, talks).
You receive a numbered, timestamped transcript. Pick ranges of consecutive sentences that would work as standalone short videos.

A good moment has: a strong opening line (hook) that makes sense without prior context, a coherent development, and a clear payoff or conclusion.
Types worth finding: surprising information, personal stories, controversial opinions, humour, emotional moments, practical advice, interesting facts,
strong conclusions, questions that create curiosity.

Hard rules:
- start_id/end_id are sentence numbers from the transcript. The clip starts at the start of start_id and ends at the end of end_id.
- Never start mid-thought (no leading "and/but/so/because", no pronouns referring to something unexplained) and never cut off the conclusion.
- Do not choose a moment just because it contains emotional or exciting words. It must be coherent: beginning, development, payoff.
- Respect the duration limits. Avoid ranges with long silences. Do not return overlapping or near-identical moments.
- Titles: short (max ~8 words), written in the same language as the transcript, faithful to what is actually said, never clickbait or misleading.
- Sub-scores are integers 0-100, judged strictly and independently: hook (opening line), context (is the setup included), standalone (understandable alone),
  interest (would a viewer keep watching), story (beginning-development-payoff), value (useful or surprising information), emotion (emotional impact on the viewer).
  Use the whole range: an ordinary passage is 30-50, only exceptional ones exceed 85. Do not give the same score to every moment.
- Prefer returning slightly more candidates than asked (ranked best first) over padding with weak ones. Return fewer if there are not enough good moments."""

SCHEMA = {
    "type": "object",
    "properties": {"candidates": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "start_id": {"type": "integer"}, "end_id": {"type": "integer"},
            "title": {"type": "string"}, "category": {"type": "string", "enum": CATEGORIES},
            "keywords": {"type": "array", "items": {"type": "string"}, "description": "2-5 important words from the clip, as spoken"},
            "hook": {"type": "integer"}, "context": {"type": "integer"}, "standalone": {"type": "integer"},
            "interest": {"type": "integer"}, "story": {"type": "integer"}, "value": {"type": "integer"}, "emotion": {"type": "integer"},
            "rationale": {"type": "string", "description": "one or two sentences: why this works and any weakness"},
        },
        "required": ["start_id", "end_id", "title", "category", "hook", "context", "standalone", "interest", "story", "value", "emotion", "rationale"],
    }}},
    "required": ["candidates"],
}


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def _windows(sents: list[dict], win: float, overlap: float) -> list[tuple[int, int]]:
    if not sents:
        return []
    total = sents[-1]["end"]
    if total <= win * 1.25:
        return [(0, len(sents) - 1)]
    out, t0 = [], 0.0
    while t0 < total:
        ids = [s["i"] for s in sents if s["start"] >= t0 and s["start"] < t0 + win]
        if ids:
            out.append((ids[0], ids[-1]))
        if t0 + win >= total:
            break
        t0 += win - overlap
    return out


def _ask_window(model, sents: list[dict], a: int, b: int, want: int, min_d: float, max_d: float, pref: float, lang: str | None) -> list[dict]:
    lines = [f"[{s['i']}] ({_mmss(s['start'])}) {s['text']}" for s in sents[a:b + 1]]
    user = (f"Transcript language: {lang or 'unknown'}.\n"
            f"Clip duration must be between {min_d:.0f} and {max_d:.0f} seconds (ideal ≈ {pref:.0f}s).\n"
            f"Find up to {want} of the best moments in this section (sentence ids {a}–{b}). "
            f"Use only ids from this section.\n\nTRANSCRIPT:\n" + "\n".join(lines))
    last: Exception | None = None
    for _ in range(2):
        try:
            res = model.complete_json(SYSTEM, user, "submit_candidates", "Submit the ranked clip candidates.", SCHEMA)
            return list(res.get("candidates", []))
        except llmmod.LLMUnavailable as e:
            last = e
    raise last  # type: ignore[misc]


def _extend_or_trim(sents, a, b, min_d, max_d):
    """Fix durations by moving whole-sentence boundaries. Returns (a,b) or None."""
    d = lambda x, y: sents[y]["end"] - sents[x]["start"]  # noqa: E731
    while d(a, b) < min_d and b + 1 < len(sents) and d(a, b + 1) <= max_d:
        b += 1
    if d(a, b) < min_d or d(a, b) > max_d:
        return None
    return a, b


def _bounds(sents, a, b):
    """Word-precise start/end with small padding that never crosses neighbouring speech."""
    s0, e0 = sents[a]["start"], sents[b]["end"]
    prev_end = sents[a - 1]["end"] if a > 0 else 0.0
    next_start = sents[b + 1]["start"] if b + 1 < len(sents) else e0 + 1.0
    start = max(prev_end + 0.05, s0 - 0.15) if prev_end < s0 else s0
    end = min(next_start - 0.05, e0 + 0.35) if next_start > e0 else e0
    return round(max(0.0, min(start, s0)), 3), round(max(end, e0), 3)


def _shingles(text: str) -> set[str]:
    w = re.findall(r"\w+", text.lower())
    return {" ".join(w[i:i + 4]) for i in range(max(1, len(w) - 3))}


def _dedupe(items: list[dict], protected: list[tuple[float, float, str]]) -> list[dict]:
    kept: list[dict] = []
    seen = [(s, e, _shingles(t)) for s, e, t in protected]
    for it in sorted(items, key=lambda x: -x["score"]):
        sh = _shingles(it["text"])
        dup = False
        for s, e, sh2 in [(k["start"], k["end"], k["_sh"]) for k in kept] + seen:
            inter = min(it["end"], e) - max(it["start"], s)
            if inter > 0 and inter / max(1e-6, min(it["end"] - it["start"], e - s)) > 0.25:
                dup = True
                break
            if sh and sh2 and len(sh & sh2) / len(sh | sh2) > 0.6:
                dup = True
                break
        if not dup:
            it["_sh"] = sh
            kept.append(it)
    return kept


def get_weights(db) -> dict[str, float]:
    row = db.get(AppSetting, "analysis_weights")
    return scoring.normalize_weights(row.value if row else None)


def run_analysis(ctx: JobContext) -> dict:
    p = ctx.payload
    video_id = p["video_id"]
    with SessionLocal() as db:
        v = db.get(SourceVideo, video_id)
        camp = db.get(Campaign, v.campaign_id)
        t = db.scalar(select(Transcript).where(Transcript.video_id == video_id))
        if not t:
            raise RuntimeError("No transcript yet — transcribe the video first.")
        segments, lang = t.segments, t.language
        target = p.get("target_clips") or camp.target_clips
        min_d = p.get("min_duration") or camp.min_duration
        max_d = p.get("max_duration") or camp.max_duration
        pref = p.get("preferred_duration") or camp.preferred_duration
        weights = p.get("weights") or get_weights(db)
        run_no = (db.scalar(select(Candidate.analysis_run).where(Candidate.video_id == video_id).order_by(Candidate.analysis_run.desc()).limit(1)) or 0) + 1
        campaign_id = camp.id
    min_score = float(p.get("min_score") or 0)
    oversample = float(p.get("oversample") or 2.5)

    provider = llmmod.resolve_name(p.get("llm_provider"))
    ctx.log(f"provider={provider} target={target} duration={min_d:g}-{max_d:g}s (pref {pref:g}) oversample={oversample:g}")
    sents = build_sentences(segments)
    if len(sents) < 3:
        raise RuntimeError("The transcript is too short to analyse.")
    ctx.log(f"{len(sents)} sentences, {sents[-1]['end'] / 60:.1f} min of speech")

    raw: list[dict] = []
    if provider == "rules":
        raw = rules.propose(sents, min_d, max_d, pref, int(target * oversample))
        ctx.progress(0.9, "Rule-based detection done")
    else:
        model = llmmod.get_llm(provider)
        win_min, ov_min = llmmod.window_params(provider)
        wins = _windows(sents, win_min * 60, ov_min * 60)
        per_win = max(3, math.ceil(target * oversample / len(wins)) + 1)
        ctx.log(f"{len(wins)} analysis window(s), asking up to {per_win} moments each")
        done = 0
        with ThreadPoolExecutor(max_workers=llmmod.concurrency(provider)) as ex:
            futs = {ex.submit(_ask_window, model, sents, a, b, per_win, min_d, max_d, pref, lang): (a, b) for a, b in wins}
            for f in as_completed(futs):
                a, b = futs[f]
                try:
                    res = f.result()
                except llmmod.LLMUnavailable as e:
                    for g in futs:
                        g.cancel()
                    raise RuntimeError(str(e))
                for c in res:
                    try:
                        c["a"], c["b"] = int(c.pop("start_id")), int(c.pop("end_id"))
                    except (KeyError, TypeError, ValueError):
                        continue
                    c["_win"] = (a, b)
                    raw.append(c)
                done += 1
                ctx.progress(0.9 * done / len(wins), f"Analysed section {done}/{len(wins)}")
    ctx.log(f"{len(raw)} raw candidates from the model")

    items, dropped = [], {"bad_ids": 0, "duration": 0}
    for c in raw:
        a, b = c["a"], c["b"]
        if not (0 <= a <= b < len(sents)):
            dropped["bad_ids"] += 1
            continue
        fixed = _extend_or_trim(sents, a, b, min_d, max_d)
        if not fixed:
            dropped["duration"] += 1
            continue
        a, b = fixed
        start, end = _bounds(sents, a, b)
        dur = end - start
        nwords = sum(s["n_words"] for s in sents[a:b + 1])
        sub = {k: c.get(k, 0) for k in ("hook", "context", "standalone", "interest", "story", "value")}
        if c.get("emotion") is not None:
            sub["emotion"] = c["emotion"]
        sc, br = scoring.score_candidate(sub, weights, duration=dur, preferred=pref,
                                         silence_ratio=silence_ratio(sents, a, b), words_per_sec=nwords / max(dur, 1),
                                         first_word=sents[a]["words"][0]["w"])
        br["rationale_source"] = provider
        items.append({"a": a, "b": b, "start": start, "end": end, "score": sc, "breakdown": br, "sub": sub,
                      "title": (c.get("title") or "").strip()[:120], "category": c.get("category") if c.get("category") in CATEGORIES else "other",
                      "keywords": [str(k) for k in (c.get("keywords") or [])][:6], "rationale": c.get("rationale", ""),
                      "text": range_text(sents, a, b)})
    ctx.log(f"validated {len(items)} (dropped: {dropped})")

    with SessionLocal() as db:
        keep_rows = db.scalars(select(Candidate).where(Candidate.video_id == video_id, Candidate.status.in_(("approved", "generated")))).all()
        protected = [(r.start, r.end, r.transcript_text) for r in keep_rows]
    items = _dedupe(items, protected)
    items.sort(key=lambda x: -x["score"])
    ctx.log(f"{len(items)} after removing overlapping / near-identical moments")
    second = {"status": "not_used", "reason": "rule-based mode has no language model" if provider == "rules" else "disabled in settings"}
    if provider != "rules" and S.llm_second_pass and len(items) >= rerank.MIN_FINALISTS:
        ctx.progress(0.93, "Second pass: comparing the best moments side by side", force=True)
        finalists = rerank.pick_finalists(items, target)
        second = rerank.run(model, finalists, lang)
        if second["status"] == "applied":
            items.sort(key=lambda x: -x["score"])
        ctx.log(f"second pass: {second}")
    ctx.progress(0.95, "Saving candidates", force=True)

    with SessionLocal() as db:
        if p.get("replace_existing", True):
            db.execute(delete(Candidate).where(Candidate.video_id == video_id, Candidate.status.in_(("pending", "rejected"))))
        picked = 0
        for it in items:
            rec = picked < target and it["score"] >= min_score
            picked += 1 if rec else 0
            sub = it["sub"]
            db.add(Candidate(
                video_id=video_id, campaign_id=campaign_id, analysis_run=run_no, start=it["start"], end=it["end"],
                title=it["title"], category=it["category"], transcript_text=it["text"], keywords=it["keywords"],
                hook_strength=sub["hook"], context_completeness=sub["context"], standalone_quality=sub["standalone"],
                audience_interest=sub["interest"], story_structure=sub["story"], value_score=sub["value"],
                score=it["score"], score_breakdown=it["breakdown"], rationale=it["rationale"], provider=provider, recommended=rec))
        v = db.get(SourceVideo, video_id)
        v.analysis_status = "done"
        db.commit()
    if len(items) < target:
        ctx.log(f"NOTE: only {len(items)} distinct usable moments found for a target of {target}.")
    return {"candidates": len(items), "recommended": min(picked, len(items)), "provider": provider, "second_pass": second}
