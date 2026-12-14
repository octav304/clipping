"""Local AI: hardware decisions, model location, the llama.cpp server manager (against a fake server), second-pass ranking and scoring."""
from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
import time

import pytest

from app.config import get_settings
from app.services import hardware, models
from app.services.analysis import llm as llmmod, local_llm, rerank, scoring

S = get_settings()
GB = 2**30


def hw(vram=0, ram=16000, cores=8):
    return hardware.Hardware("Windows 11", "cpu", cores, cores * 2, ram, [hardware.Gpu("RTX 3060", vram, "555")] if vram else [])


# ---------------------------------------------------------------- hardware decisions
def test_parse_nvidia_smi():
    g = hardware.parse_nvidia_smi("NVIDIA GeForce RTX 3060, 12288, 555.85\nNVIDIA T400, 2048, 555.85\n")
    assert [(x.name, x.vram_mb) for x in g] == [("NVIDIA GeForce RTX 3060", 12288), ("NVIDIA T400", 2048)]
    assert hardware.parse_nvidia_smi("") == [] and hardware.parse_nvidia_smi("garbage line") == []


def test_cpu_only_plan():
    p = hardware.llm_plan(hw(), model_bytes=int(2.5 * GB), ctx=8192)
    assert p["backend"] == "cpu" and p["gpu_layers"] == 0 and p["threads"] == 8 and p["notes"] == []


def test_gpu_with_enough_vram_offloads_everything():
    p = hardware.llm_plan(hw(vram=12288), model_bytes=int(2.5 * GB), ctx=8192)
    assert p["backend"] == "cuda" and p["gpu_layers"] == 999


def test_gpu_with_too_little_vram_offloads_part_and_says_so():
    p = hardware.llm_plan(hw(vram=4096), model_bytes=int(4.7 * GB), ctx=8192, total_layers=28)
    assert p["backend"] == "cuda" and 0 < p["gpu_layers"] < 28 and any("layers go to the GPU" in n for n in p["notes"])


def test_tiny_gpu_is_ignored():
    assert hardware.llm_plan(hw(vram=2048), model_bytes=int(2.5 * GB), ctx=8192)["backend"] == "cpu"


def test_gpu_without_cuda_build_falls_back_with_a_note():
    p = hardware.llm_plan(hw(vram=12288), model_bytes=int(2.5 * GB), ctx=8192, have_cuda_build=False)
    assert p["backend"] == "cpu" and any("no CUDA build" in n for n in p["notes"])


def test_low_ram_is_warned_about():
    p = hardware.llm_plan(hw(ram=3000), model_bytes=int(2.5 * GB), ctx=8192)
    assert any("RAM" in n for n in p["notes"])


def test_forced_cuda_without_gpu_warns():
    p = hardware.llm_plan(hw(), model_bytes=int(2.5 * GB), ctx=8192, backend="cuda")
    assert p["backend"] == "cpu" and any("CUDA was requested" in n for n in p["notes"])


def test_whisper_plan():
    assert hardware.whisper_plan(hw())["compute_type"] == "int8" and hardware.whisper_plan(hw())["device"] == "cpu"
    g = hardware.whisper_plan(hw(vram=8192))
    assert g["device"] == "cuda" and g["compute_type"] == "float16"
    assert hardware.whisper_plan(hw(vram=8192), device="cpu")["device"] == "cpu"


# ---------------------------------------------------------------- scoring: emotion never invented
def test_missing_emotion_is_left_out_not_zeroed():
    w = scoring.DEFAULT_WEIGHTS
    base = dict(duration=30, preferred=30, silence_ratio=0, words_per_sec=2.5, first_word="Cum")
    sub = {"hook": 60, "context": 60, "standalone": 60, "interest": 60, "story": 60, "value": 60}
    s_no, b_no = scoring.score_candidate(sub, w, **base)
    assert s_no == 60.0 and "emotion" not in b_no["dimensions"] and abs(sum(b_no["weights"].values()) - 1) < 0.01
    s_hi, b_hi = scoring.score_candidate({**sub, "emotion": 100}, w, **base)
    s_lo, _ = scoring.score_candidate({**sub, "emotion": 0}, w, **base)
    assert s_lo < s_no < s_hi and b_hi["dimensions"]["emotion"] == 100


# ---------------------------------------------------------------- second pass
def fin(n, score=70.0):
    return [{"score": score, "breakdown": {}, "title": f"t{i}", "text": "word " * 50, "start": 0, "end": 30} for i in range(n)]


def test_second_pass_is_zero_sum_and_orders_by_rank():
    f = fin(8)
    r = rerank.apply_ranking(f, [5, 2, 0, 1, 3, 4, 6, 7])
    assert r["status"] == "applied"
    assert abs(sum(x["score"] for x in f) - 8 * 70) < 0.6            # no inflation: the total is unchanged (rounding aside)
    assert f[5]["score"] == 78.0 and f[7]["score"] == 62.0           # best +8, worst −8
    assert [x["score"] for x in sorted(f, key=lambda x: -x["score"])][0] == f[5]["score"]
    assert f[5]["breakdown"]["second_pass"]["rank"] == 1 and f[7]["breakdown"]["second_pass"]["rank"] == 8


def test_second_pass_with_garbage_is_skipped_and_scores_untouched():
    f = fin(8)
    for bad in ([], [1, 2], [99, 98, 97, 96, 95, 94, 93, 92], ["a", "b"]):
        r = rerank.apply_ranking(f, [x for x in bad if isinstance(x, int)])
        assert r["status"] == "skipped"
    assert all(x["score"] == 70 and "second_pass" not in x["breakdown"] for x in f)


def test_second_pass_forgotten_ids_sit_in_the_middle():
    f = fin(10)
    r = rerank.apply_ranking(f, [3, 1, 4, 0, 2, 5, 6, 7, 8])         # id 9 forgotten
    assert r["status"] == "applied" and f[9]["breakdown"]["second_pass"]["rank"] is None
    assert abs(f[9]["breakdown"]["second_pass"]["adjustment"]) <= 2.0


def test_too_few_finalists_skip():
    assert rerank.apply_ranking(fin(3), [0, 1, 2])["status"] == "skipped"


def test_run_survives_a_failing_model():
    class Boom:
        def complete_json(self, *a, **k):
            raise llmmod.LLMUnavailable("down")
    f = fin(6)
    r = rerank.run(Boom(), f, "ro")
    assert r["status"] == "skipped" and "down" in r["reason"] and all(x["score"] == 70 for x in f)


def test_run_uses_the_models_ranking_and_notes():
    class M:
        def complete_json(self, system, user, name, desc, schema):
            assert "[0]" in user and "[5]" in user and "ro" in user
            return {"ranking": [5, 4, 3, 2, 1, 0], "notes": [{"id": 5, "note": "strong hook"}]}
    f = fin(6)
    assert rerank.run(M(), f, "ro")["status"] == "applied"
    assert f[5]["score"] > f[0]["score"] and f[5]["breakdown"]["second_pass"]["note"] == "strong hook"


# ---------------------------------------------------------------- bundled model location
def make_models(tmp_path, with_llm=True, with_whisper=True, with_exe=True):
    d = tmp_path / "models"
    (d / "llm").mkdir(parents=True)
    (d / "llama" / "cpu").mkdir(parents=True)
    (d / "whisper" / "wh").mkdir(parents=True)
    man = {"whisper": {"default": "wh", "entries": {"wh": {"dir": "whisper/wh", "approx_mb": 1}}},
           "llm": {"default": "big", "bundle": ["small", "big"], "entries": {
               "small": {"file": "small.gguf", "approx_mb": 2000, "ctx": 4096, "layers": 30},
               "big": {"file": "big.gguf", "approx_mb": 4700, "ctx": 8192, "layers": 28}}},
           "llama_cpp": {"cpu_dir": "llama/cpu", "cuda_dir": "llama/cuda"}}
    (d / "manifest.json").write_text(json.dumps(man))
    if with_llm:
        (d / "llm" / "small.gguf").write_bytes(b"x" * 100)
        (d / "llm" / "big.gguf").write_bytes(b"x" * 200)
    if with_whisper:
        (d / "whisper" / "wh" / "model.bin").write_bytes(b"x")
    if with_exe:
        (d / "llama" / "cpu" / models.exe_name()).write_bytes(b"x")
    return d


def test_status_reports_missing_pieces(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "models_dir", make_models(tmp_path, with_llm=False, with_exe=False))
    st = models.status()
    assert not st["ok"] and any("language model" in p for p in st["problems"]) and any("llama.cpp" in p for p in st["problems"])
    assert not llmmod.local_available()


def test_status_ok_and_pick_prefers_the_biggest_that_fits(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "models_dir", make_models(tmp_path))
    assert models.status()["ok"]
    assert models.pick_llm("auto", ram_mb=32000)[0] == "big"
    assert models.pick_llm("auto", ram_mb=4000)[0] == "small"              # too little RAM for the big one → the small one
    assert models.pick_llm("small")[0] == "small"
    with pytest.raises(models.ModelMissing):
        models.pick_llm("nope")


def test_whisper_resolution_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "models_dir", make_models(tmp_path))
    monkeypatch.setattr(S, "whisper_model", "auto")
    path, desc = models.resolve_whisper()
    assert path.endswith("wh") and "bundled" in desc
    monkeypatch.setattr(S, "offline", True)
    monkeypatch.setattr(S, "whisper_model", "large-v2")
    with pytest.raises(models.ModelMissing):
        models.resolve_whisper()                                           # offline → never "download on first use"
    monkeypatch.setattr(S, "models_dir", make_models(tmp_path / "x", with_whisper=False))
    monkeypatch.setattr(S, "whisper_model", "auto")
    with pytest.raises(models.ModelMissing):
        models.resolve_whisper()


def test_provider_resolution(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "models_dir", make_models(tmp_path))
    monkeypatch.setattr(S, "llm_provider", "auto")
    monkeypatch.setattr(S, "anthropic_api_key", None)
    monkeypatch.setattr(S, "openai_api_key", None)
    assert llmmod.resolve_name() == "local"
    monkeypatch.setattr(S, "anthropic_api_key", "k")
    assert llmmod.resolve_name() == "anthropic"                            # a key the user chose to configure still works…
    monkeypatch.setattr(S, "offline", True)
    assert llmmod.resolve_name() == "local"                                # …but never in offline mode
    with pytest.raises(llmmod.LLMUnavailable, match="offline"):
        llmmod.resolve_name("anthropic")
    assert llmmod.window_params("local")[0] < llmmod.window_params("anthropic")[0] and llmmod.concurrency("local") == 1


# ---------------------------------------------------------------- the llama.cpp manager against a fake server
FAKE = textwrap.dedent('''
    import json, sys, http.server
    a = sys.argv
    port = int(a[a.index("--port") + 1]); key = a[a.index("--api-key") + 1]
    seen = {"args": a[1:]}
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *x): pass
        def _ok(self, obj, code=200):
            b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer " + key: return self._ok({"error": "auth"}, 401)
            self._ok({"status": "ok"})
        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer " + key: return self._ok({"error": "auth"}, 401)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            rf = body["response_format"]
            assert rf["type"] == "json_schema" and rf["json_schema"]["schema"]["type"] == "object"
            user = body["messages"][1]["content"]
            if "BREAK" in user: return self._ok({"choices": [{"message": {"content": "{not json"}, "finish_reason": "stop"}]})
            if "TRUNC" in user: return self._ok({"choices": [{"message": {"content": "{\\"a\\":"}, "finish_reason": "length"}]})
            if "ARGS" in user: return self._ok({"choices": [{"message": {"content": json.dumps({"args": seen["args"]})}, "finish_reason": "stop"}]})
            self._ok({"choices": [{"message": {"content": json.dumps({"candidates": []})}, "finish_reason": "stop"}]})
    http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
''')


@pytest.fixture()
def fake_engine(tmp_path, monkeypatch):
    d = make_models(tmp_path, with_exe=False)
    exe = d / "llama" / "cpu" / models.exe_name()
    script = d / "llama" / "cpu" / "fake_server.py"
    script.write_text(FAKE)
    if sys.platform == "win32":
        exe = exe.with_suffix(".cmd")
        exe.write_text(f'@"{sys.executable}" "{script}" %*')
    else:
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(S, "models_dir", d)
    monkeypatch.setattr(S, "local_llm", "auto")
    monkeypatch.setattr(S, "local_llm_idle_seconds", 0)
    local_llm.SERVER.stop()
    yield d
    local_llm.SERVER.stop()


SCHEMA = {"type": "object", "properties": {"candidates": {"type": "array", "items": {"type": "object"}}}}


def test_manager_starts_engine_once_with_the_planned_arguments(fake_engine):
    m = local_llm.LocalLLM()
    assert m.name == "local" and m.model in ("small", "big")
    pid = local_llm.SERVER._proc.pid
    assert m.complete_json("sys", "hello", "t", "d", SCHEMA) == {"candidates": []}
    local_llm.LocalLLM().complete_json("sys", "hello", "t", "d", SCHEMA)
    assert local_llm.SERVER._proc.pid == pid                                # reused, not restarted per request
    args = local_llm.LocalLLM().complete_json("sys", "ARGS", "t", "d", {"type": "object", "properties": {"args": {}}})["args"]
    assert args[args.index("--host") + 1] == "127.0.0.1" and "--api-key" in args and args[args.index("-ngl") + 1] == "0"
    assert args[args.index("--parallel") + 1] == "1"


def test_manager_reports_bad_json_and_truncation_clearly(fake_engine):
    m = local_llm.LocalLLM()
    with pytest.raises(llmmod.LLMUnavailable, match="invalid JSON"):
        m.complete_json("s", "BREAK", "t", "d", SCHEMA)
    with pytest.raises(llmmod.LLMUnavailable, match="ran out of output space"):
        m.complete_json("s", "TRUNC", "t", "d", SCHEMA)


def test_manager_restarts_a_dead_engine_and_stops_cleanly(fake_engine):
    m = local_llm.LocalLLM()
    old = local_llm.SERVER._proc
    old.kill(); old.wait()
    assert m.complete_json("s", "hi", "t", "d", SCHEMA) == {"candidates": []}
    assert local_llm.SERVER._proc.pid != old.pid
    local_llm.SERVER.stop()
    assert not local_llm.SERVER.alive()


def test_engine_is_protected_by_an_api_key(fake_engine):
    import httpx
    local_llm.LocalLLM()
    r = httpx.get(f"http://127.0.0.1:{local_llm.SERVER.port}/health")
    assert r.status_code == 401


def test_missing_engine_gives_actionable_error(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "models_dir", make_models(tmp_path, with_exe=False))
    local_llm.SERVER.stop()
    with pytest.raises(llmmod.LLMUnavailable, match="llama.cpp engine is missing"):
        local_llm.LocalLLM()




# ---------------------------------------------------------------- the whole analysis path with a fake model
class Ctx:
    def __init__(self, payload):
        self.payload, self.lines = payload, []

    def log(self, m):
        self.lines.append(m)

    def progress(self, *a, **k):
        pass


def make_video(minutes=40):
    from app import models as m
    from app.db import SessionLocal
    sents = []
    t = 0.0
    i = 0
    while t < minutes * 60:
        words = f"Cuvinte numărul {i} despre banii și viitorul nostru împreună astăzi acum.".split()
        ws = [{"w": w, "s": round(t + k * 0.4, 2), "e": round(t + k * 0.4 + 0.35, 2)} for k, w in enumerate(words)]
        sents.append({"start": ws[0]["s"], "end": ws[-1]["e"], "text": " ".join(words), "words": ws})
        t += len(words) * 0.4 + 0.3
        i += 1
    with SessionLocal() as db:
        camp = m.Campaign(name="AN", creator="x", min_duration=15, max_duration=45, preferred_duration=30, target_clips=4)
        db.add(camp)
        db.commit()
        v = m.SourceVideo(campaign_id=camp.id, filename="a.mp4", import_status="done", duration=t, storage_key="x")
        db.add(v)
        db.commit()
        db.add(m.Transcript(video_id=v.id, segments=sents, language="ro", provider="import", word_timing="exact"))
        db.commit()
        return camp.id, v.id, len(sents)


class FakeModel:
    """Looks at the sentence ids in the prompt and proposes two moments per window; ranks by title when asked to rank."""
    name = "local"
    def __init__(self):
        self.window_calls, self.rank_calls = [], 0

    def complete_json(self, system, user, tool, desc, schema):
        import re
        if tool == "submit_ranking":
            self.rank_calls += 1
            n = len(re.findall(r"^\[\d+\]", user, re.M))
            return {"ranking": list(range(n))[::-1], "notes": [{"id": n - 1, "note": "best one"}]}
        ids = [int(x) for x in re.findall(r"^\[(\d+)\]", user, re.M)]
        self.window_calls.append((ids[0], ids[-1]))
        out = []
        for off in (len(ids) // 4, len(ids) // 2):
            a = ids[off]
            out.append({"start_id": a, "end_id": a + 5, "title": f"Moment {a}", "category": "advice", "keywords": ["bani"],
                        "hook": 70, "context": 70, "standalone": 70, "interest": 70, "story": 70, "value": 70, "emotion": 60 + off % 20,
                        "rationale": "fake"})
        return {"candidates": out}


def test_analysis_runs_windows_with_overlap_second_pass_and_records_the_provider(monkeypatch):
    from sqlalchemy import select
    from app import models as m
    from app.db import SessionLocal
    from app.services.analysis import engine
    camp, vid, n = make_video()
    fake = FakeModel()
    monkeypatch.setattr(llmmod, "resolve_name", lambda requested=None: "local")
    monkeypatch.setattr(llmmod, "get_llm", lambda name: fake)
    monkeypatch.setattr(S, "local_llm_window_minutes", 7.0)
    monkeypatch.setattr(S, "local_llm_window_overlap_minutes", 2.0)
    ctx = Ctx({"video_id": vid, "llm_provider": "local"})
    out = engine.run_analysis(ctx)
    assert out["provider"] == "local" and out["second_pass"]["status"] == "applied" and fake.rank_calls == 1
    # 40 min with 7-minute windows overlapping by 2 minutes ⇒ consecutive windows share sentences (context is preserved)
    assert len(fake.window_calls) >= 7
    for (a1, b1), (a2, b2) in zip(fake.window_calls, fake.window_calls[1:]):
        assert a2 <= b1, "windows must overlap"
    with SessionLocal() as db:
        cands = list(db.scalars(select(m.Candidate).where(m.Candidate.video_id == vid).order_by(m.Candidate.score.desc())))
    assert cands and all(c.provider == "local" for c in cands)
    assert all("emotion" in c.score_breakdown["dimensions"] for c in cands)
    assert any("second_pass" in c.score_breakdown for c in cands)
    assert sum(1 for c in cands if c.recommended) == 4
    assert all(c.score <= 100 for c in cands)


def test_rule_based_mode_is_never_labelled_as_a_model(monkeypatch):
    from sqlalchemy import select
    from app import models as m
    from app.db import SessionLocal
    from app.services.analysis import engine
    camp, vid, n = make_video(minutes=12)
    monkeypatch.setattr(llmmod, "resolve_name", lambda requested=None: "rules")
    out = engine.run_analysis(Ctx({"video_id": vid, "llm_provider": "rules"}))
    assert out["provider"] == "rules" and out["second_pass"]["status"] == "not_used"
    with SessionLocal() as db:
        cands = list(db.scalars(select(m.Candidate).where(m.Candidate.video_id == vid)))
    assert cands and all(c.provider == "rules" and "emotion" not in c.score_breakdown["dimensions"] for c in cands)
