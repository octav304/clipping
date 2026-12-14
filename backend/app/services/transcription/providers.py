from __future__ import annotations

import json
import math
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from ...config import get_settings
from ...jobs.queue import JobContext
from .. import hardware, media, models
from .base import TranscriptResult, TranscriptionError, estimate_words, normalize_segments, parse_ts

S = get_settings()


# ----------------------------------------------------------- local faster-whisper
def load_wav_16k(path: Path):
    """The 16 kHz mono 16-bit WAV that media.extract_audio_wav writes, as float32 samples in [-1, 1]; None if it is anything else."""
    import wave

    import numpy as np
    try:
        with wave.open(str(path), "rb") as w:
            if w.getnchannels() != 1 or w.getframerate() != 16000 or w.getsampwidth() != 2:
                return None
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError, OSError):
        return None
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


class FasterWhisperProvider:
    name = "faster-whisper"
    _model = None
    _desc = ""
    _lock = threading.Lock()

    def available(self) -> tuple[bool, str]:
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return False, "faster-whisper is not installed (pip install faster-whisper)."
        try:
            _, desc = models.resolve_whisper()
        except models.ModelMissing as e:
            return False, str(e)
        hardware.add_cuda_dll_dirs()
        plan = hardware.whisper_plan(hardware.detect(), device=S.whisper_device, compute_type=S.whisper_compute_type)
        gpu = f", GPU {plan['gpu']['name']}" if plan["gpu"] else ", CPU"
        return True, f"{desc}{gpu} ({plan['compute_type']})"

    def _load(self, ctx: JobContext):
        with self._lock:
            if FasterWhisperProvider._model is None:
                from faster_whisper import WhisperModel

                try:
                    path, desc = models.resolve_whisper()
                except models.ModelMissing as e:
                    raise TranscriptionError(str(e)) from e
                plan = hardware.whisper_plan(hardware.detect(), device=S.whisper_device, compute_type=S.whisper_compute_type)
                ctx.progress(0.02, f"Loading speech model {desc} on {plan['device'].upper()}", force=True)
                kw = dict(device=plan["device"], compute_type=plan["compute_type"], cpu_threads=plan["cpu_threads"],
                          local_files_only=S.offline or Path(path).is_dir())
                try:
                    FasterWhisperProvider._model = WhisperModel(path, **kw)
                except Exception as e:  # noqa: BLE001
                    if plan["device"] == "cuda":  # a broken/missing CUDA runtime must not make transcription impossible
                        ctx.log(f"GPU load failed ({e}); falling back to the CPU")
                        kw.update(device="cpu", compute_type="int8")
                        try:
                            FasterWhisperProvider._model = WhisperModel(path, **kw)
                        except Exception as e2:  # noqa: BLE001
                            raise TranscriptionError(f"Could not load the speech model {desc}: {e2}") from e2
                    else:
                        raise TranscriptionError(
                            f"Could not load the speech model {desc}: {e}. "
                            + ("Reinstall Clip Factory." if S.offline else
                               "If this machine is offline, set CLIPFACTORY_WHISPER_MODEL to a model folder, or use CLIPFACTORY_STT_PROVIDER=openai.")
                        ) from e
                FasterWhisperProvider._desc = desc
            return FasterWhisperProvider._model

    def transcribe(self, audio: Path, *, language, duration, ctx) -> TranscriptResult:
        model = self._load(ctx)
        lang = None if language in (None, "", "auto") else language
        # Our own 16 kHz mono WAV is handed over as samples, so faster-whisper never needs PyAV to decode it
        # (a PyAV/faster-whisper version mismatch broke exactly that path in the Windows build).
        samples = load_wav_16k(audio)
        segs_iter, info = model.transcribe(samples if samples is not None else str(audio), language=lang, word_timestamps=True, vad_filter=True,
                                           beam_size=5, condition_on_previous_text=False)
        ctx.log(f"detected language: {info.language} (p={info.language_probability:.2f})")
        segs: list[dict[str, Any]] = []
        for s in segs_iter:
            words = [{"w": w.word, "s": w.start, "e": w.end} for w in (s.words or [])]
            segs.append({"start": s.start, "end": s.end, "text": s.text, "words": words})
            if duration:
                ctx.progress(0.05 + 0.93 * min(1.0, s.end / duration), "Transcribing")
        return TranscriptResult(info.language, normalize_segments(segs), self.name, FasterWhisperProvider._desc or S.whisper_model)


# ------------------------------------------------------------------- OpenAI API
class OpenAIWhisperProvider:
    name = "openai"
    CHUNK_SEC = 600

    def available(self) -> tuple[bool, str]:
        if S.offline:
            return False, "Disabled: Clip Factory is running in offline mode."
        if not S.openai_api_key:
            return False, "OPENAI_API_KEY is not set."
        return True, f"OpenAI '{S.openai_stt_model}'"

    def transcribe(self, audio: Path, *, language, duration, ctx) -> TranscriptResult:
        ok, why = self.available()
        if not ok:
            raise TranscriptionError(why)
        from openai import OpenAI

        client = OpenAI(api_key=S.openai_api_key, base_url=S.openai_base_url)
        n = max(1, math.ceil(duration / self.CHUNK_SEC))
        segs: list[dict[str, Any]] = []
        lang_found = None
        for i in range(n):
            off = i * self.CHUNK_SEC
            chunk = audio.with_name(f"{audio.stem}.chunk{i}.mp3")
            media.run_ffmpeg(["-ss", str(off), "-t", str(self.CHUNK_SEC), "-i", str(audio), "-ac", "1", "-ar", "16000",
                              "-b:a", "48k", str(chunk)], ctx=ctx)
            ctx.progress(0.05 + 0.9 * i / n, f"Transcribing part {i + 1}/{n} (OpenAI)")
            try:
                with open(chunk, "rb") as f:
                    kw: dict[str, Any] = dict(model=S.openai_stt_model, file=f, response_format="verbose_json",
                                              timestamp_granularities=["word", "segment"])
                    if language not in (None, "", "auto"):
                        kw["language"] = language
                    r = client.audio.transcriptions.create(**kw)
            except Exception as e:  # noqa: BLE001
                raise TranscriptionError(f"OpenAI transcription failed: {e}") from e
            finally:
                chunk.unlink(missing_ok=True)
            lang_found = lang_found or getattr(r, "language", None)
            words = [{"w": w.word, "s": w.start + off, "e": w.end + off} for w in (getattr(r, "words", None) or [])]
            for sg in getattr(r, "segments", None) or []:
                s0, e0 = sg.start + off, sg.end + off
                sw = [w for w in words if w["s"] >= s0 - 0.01 and w["s"] < e0]
                segs.append({"start": s0, "end": e0, "text": sg.text, "words": sw})
        return TranscriptResult(lang_found, normalize_segments(segs), self.name, S.openai_stt_model)


# ------------------------------------------------------------------- imported
def parse_subtitle_text(raw: str) -> list[dict[str, Any]]:
    """SRT or WebVTT → segments with *estimated* word timing."""
    raw = raw.replace("\r\n", "\n").replace("﻿", "")
    blocks = re.split(r"\n\s*\n", raw.strip())
    segs = []
    for b in blocks:
        lines = [l for l in b.split("\n") if l.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, c = lines[idx].split("-->")[:2]
        try:
            start, end = parse_ts(a), parse_ts(c.strip().split()[0])
        except ValueError:
            continue
        text = " ".join(re.sub(r"<[^>]+>", "", l).strip() for l in lines[idx + 1:]).strip()
        if text:
            segs.append({"start": start, "end": end, "text": text, "words": estimate_words(text, start, end)})
    return segs


def import_transcript(filename: str, raw: str, language: str | None) -> TranscriptResult:
    name = filename.lower()
    if name.endswith(".json"):
        data = json.loads(raw)
        segs = data["segments"] if isinstance(data, dict) else data
        native = all(s.get("words") for s in segs)
        for s in segs:
            if not s.get("words"):
                s["words"] = estimate_words(s.get("text", ""), float(s["start"]), float(s["end"]))
            else:  # accept whisper style {word,start,end}
                s["words"] = [{"w": w.get("w", w.get("word", "")), "s": w.get("s", w.get("start")), "e": w.get("e", w.get("end"))} for w in s["words"]]
        res = normalize_segments(segs)
        return TranscriptResult(language or (data.get("language") if isinstance(data, dict) else None), res, "import", "json",
                                "native" if native else "estimated")
    segs = parse_subtitle_text(raw)
    if not segs:
        raise TranscriptionError("No subtitle cues found. Expected SRT, WebVTT or JSON with segments.")
    return TranscriptResult(language, normalize_segments(segs), "import", "srt/vtt", "estimated",
                            ["Word timings were estimated inside each subtitle cue."])


# -------------------------------------------------------- optional diarization
def diarize_available() -> bool:
    try:
        import pyannote.audio  # noqa: F401
    except ImportError:
        return False
    return bool(S.hf_token)


def assign_speakers(audio: Path, segments: list[dict[str, Any]]) -> bool:
    """Needs `pip install pyannote.audio` + HF_TOKEN (and accepting the model terms). Returns True if applied."""
    if not diarize_available():
        return False
    from pyannote.audio import Pipeline

    pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=S.hf_token)
    dia = pipe(str(audio))
    turns = [(t.start, t.end, spk) for t, _, spk in dia.itertracks(yield_label=True)]
    names: dict[str, str] = {}
    for s in segments:
        best, bo = None, 0.0
        for a, b, spk in turns:
            o = min(b, s["end"]) - max(a, s["start"])
            if o > bo:
                best, bo = spk, o
        if best:
            names.setdefault(best, f"Speaker {len(names) + 1}")
            s["speaker"] = names[best]
    return True
