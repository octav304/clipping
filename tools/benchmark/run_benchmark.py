#!/usr/bin/env python3
"""Compare local models with each other and with Claude/OpenAI on YOUR transcripts.

Put transcripts in tools/benchmark/data/ (SRT, VTT or Whisper-style JSON, e.g. episode1.srt). Optional human labels:
episode1.labels.json = [{"start": 61.0, "end": 98.5}, ...]  (the moments YOU would clip). Without labels the comparison is only
"agrees with Claude", which measures similarity, not quality — the report says so.

  python run_benchmark.py --data data --models-dir ../../models --local gemma-3-4b-it,qwen2.5-7b-instruct --reference anthropic --target 5 --max-minutes 25

Runs offline for the local models (a llama.cpp server on 127.0.0.1). Reference providers need ANTHROPIC_API_KEY / OPENAI_API_KEY."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "backend"))
import metrics as M  # noqa: E402


class Ctx:
    def __init__(self, payload):
        self.payload = payload

    def log(self, m):
        print("   ·", m, flush=True)

    def progress(self, *a, **k):
        pass


def load_segments(path: Path, max_minutes: float):
    from app.services.transcription.providers import import_transcript

    res = import_transcript(path.name, path.read_text(encoding="utf-8-sig"), None)
    segs = [s for s in res.segments if s["start"] < max_minutes * 60] if max_minutes else res.segments
    return segs, res.language


def labels_for(path: Path):
    f = path.with_suffix("").with_suffix(".labels.json") if path.suffix != ".json" else path.with_name(path.stem + ".labels.json")
    f = path.parent / (path.stem + ".labels.json")
    if f.is_file():
        return [(float(x["start"]), float(x["end"])) for x in json.loads(f.read_text(encoding="utf-8"))]
    return None


def run_one(segs, lang, name, provider, target, second_pass, local_model=None):
    from sqlalchemy import select

    from app import models as m
    from app.config import get_settings
    from app.db import SessionLocal
    from app.services.analysis import engine

    S = get_settings()
    S.llm_second_pass = second_pass
    if local_model:
        S.local_llm = local_model
    with SessionLocal() as db:
        c = m.Campaign(name=f"bench-{name}", creator="bench", min_duration=20, max_duration=60, preferred_duration=40, target_clips=target)
        db.add(c)
        db.commit()
        v = m.SourceVideo(campaign_id=c.id, filename=name, import_status="done", duration=segs[-1]["end"], storage_key="x")
        db.add(v)
        db.commit()
        db.add(m.Transcript(video_id=v.id, segments=segs, language=lang, provider="import", word_timing="estimated"))
        db.commit()
        vid = v.id
    t0 = time.time()
    err = None
    out = {}
    try:
        out = engine.run_analysis(Ctx({"video_id": vid, "llm_provider": provider}))
    except Exception as e:  # noqa: BLE001  (a model that cannot produce usable output is a result, not a crash)
        err = f"{type(e).__name__}: {e}"
    secs = round(time.time() - t0, 1)
    with SessionLocal() as db:
        rows = list(db.scalars(select(m.Candidate).where(m.Candidate.video_id == vid).order_by(m.Candidate.score.desc())))
        picks = [(r.start, r.end) for r in rows if r.recommended]
        allc = [(r.start, r.end) for r in rows]
        return {"picks": picks, "all": allc, "texts": [r.transcript_text for r in rows if r.recommended], "scores": [r.score for r in rows],
                "titles": [r.title for r in rows if r.recommended], "seconds": secs, "error": err, "second_pass": out.get("second_pass", {}).get("status")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=HERE / "data")
    ap.add_argument("--models-dir", type=Path, required=True)
    ap.add_argument("--local", default="", help="comma list of local model ids from models/manifest.json (GGUF files must be present)")
    ap.add_argument("--reference", default="", help="anthropic and/or openai (needs the API key in the environment)")
    ap.add_argument("--target", type=int, default=5)
    ap.add_argument("--max-minutes", type=float, default=30)
    ap.add_argument("--out", type=Path, default=HERE / "report")
    a = ap.parse_args()

    files = sorted(p for p in a.data.glob("*") if p.suffix.lower() in (".srt", ".vtt", ".json") and not p.name.endswith(".labels.json"))
    if not files:
        print(f"No transcripts found in {a.data}. Add .srt/.vtt/.json files (see the README in that folder).", file=sys.stderr)
        return 2
    tmp = tempfile.mkdtemp(prefix="cfbench-")
    os.environ.update(CLIPFACTORY_DATA_DIR=tmp, CLIPFACTORY_MODELS_DIR=str(a.models_dir.resolve()), CLIPFACTORY_LLM_CONCURRENCY="1")
    from app.db import init_db

    init_db()
    refs = [r for r in a.reference.split(",") if r]
    local = [x for x in a.local.split(",") if x]
    configs = [(r, r, None, True) for r in refs] + [(f"local:{m}", "local", m, True) for m in local] + \
              [(f"local:{m} (no 2nd pass)", "local", m, False) for m in local]
    results: dict = {c[0]: {} for c in configs}
    for f in files:
        segs, lang = load_segments(f, a.max_minutes)
        human = labels_for(f)
        print(f"\n=== {f.name}: {segs[-1]['end'] / 60:.1f} min, {len(segs)} segments, human labels: {len(human) if human else 'none'}", flush=True)
        for label, provider, lm, sp in configs:
            print(f"-- {label}", flush=True)
            results[label][f.name] = run_one(segs, lang, f"{f.stem}-{label}", provider, a.target, sp, lm)
            results[label][f.name]["human"] = human
    report = summarise(results, refs, a)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "benchmark.json").write_text(json.dumps({"summary": report["summary"], "raw": results}, indent=1, default=list), encoding="utf-8")
    (a.out / "benchmark.md").write_text(report["markdown"], encoding="utf-8")
    print("\n" + report["markdown"])
    return 0


def summarise(results: dict, refs: list[str], a) -> dict:
    ref_name = refs[0] if refs else None
    summary = {}
    for label, per in results.items():
        vs_h, vs_r, spreads, bq, secs, fails, sp_shift = [], [], [], [], [], 0, []
        for fname, r in per.items():
            if r["error"]:
                fails += 1
            secs.append(r["seconds"])
            if r["human"]:
                vs_h.append(M.agreement(r["picks"], r["human"]))
            if ref_name and label != ref_name and not results[ref_name][fname]["error"]:
                vs_r.append(M.agreement(r["picks"], results[ref_name][fname]["picks"]))
            spreads += r["scores"]
            bq += r["texts"]
        summary[label] = {"vs_human": M.pool(vs_h), "vs_reference": M.pool(vs_r), "score_spread": M.score_spread(spreads),
                          "boundaries": M.boundary_quality(bq), "failed_transcripts": fails, "transcripts": len(per),
                          "avg_seconds": round(sum(secs) / max(1, len(secs)), 1)}
    # second-pass effect: how many of the model's picks change when the second pass is switched off
    for label in list(results):
        if label.endswith("(no 2nd pass)"):
            base = label.replace(" (no 2nd pass)", "")
            changed = []
            for fname, r in results[label].items():
                w = results.get(base, {}).get(fname)
                if w and w["picks"] and r["picks"]:
                    changed.append(round(1 - M.agreement(w["picks"], r["picks"], thr=0.8)["recall"], 2))
            if changed:
                summary[base]["second_pass_changed_share_of_picks"] = round(sum(changed) / len(changed), 2)
    md = ["# Moment-detection benchmark", "",
          f"Transcripts: {len(next(iter(results.values())))} · target {a.target} clips each · first {a.max_minutes:g} min of each.", ""]
    n_h = sum(1 for r in next(iter(results.values())).values() if r["human"])
    if not n_h:
        md += ["> **No human labels were supplied.** The 'vs reference' columns measure *similarity to " + (ref_name or "nothing") +
               "*, not quality. Do not choose a model on this alone.", ""]
    if len(next(iter(results.values()))) < 5:
        md += ["> Fewer than 5 transcripts: differences below ~10 points are noise.", ""]
    md += ["| Model | recall vs human | recall vs " + (ref_name or "ref") + " | mean IoU | score stdev | share ≥85 | starts mid-thought | ends mid-sentence | failed | avg s |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for label, s in summary.items():
        h, r = s["vs_human"], s["vs_reference"]
        md.append(f"| {label} | {h.get('recall', '–')} | {r.get('recall', '–')} | {(h if h.get('transcripts') else r).get('mean_iou', '–')} | "
                  f"{s['score_spread'].get('stdev', '–')} | {s['score_spread'].get('share_ge_85', '–')} | {s['boundaries'].get('starts_mid_thought', '–')} | "
                  f"{s['boundaries'].get('ends_mid_sentence', '–')} | {s['failed_transcripts']}/{s['transcripts']} | {s['avg_seconds']} |")
    key = "vs_human" if n_h else "vs_reference"
    ranked = sorted((l for l in summary if l.startswith("local:") and "no 2nd" not in l and summary[l][key].get("recall") is not None),
                    key=lambda l: (-summary[l][key]["recall"], summary[l]["avg_seconds"]))
    if ranked:
        md += ["", f"**Best local configuration by recall {'against your labels' if n_h else 'against ' + str(ref_name) + ' (similarity only)'}: `{ranked[0]}`**"]
    return {"summary": summary, "markdown": "\n".join(md)}


if __name__ == "__main__":
    sys.exit(main())
