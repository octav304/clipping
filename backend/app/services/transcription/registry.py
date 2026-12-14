from __future__ import annotations

from ...config import get_settings
from .providers import FasterWhisperProvider, OpenAIWhisperProvider, diarize_available

S = get_settings()
_PROVIDERS = {"faster-whisper": FasterWhisperProvider(), "openai": OpenAIWhisperProvider()}


def get_provider(name: str | None = None):
    name = name or S.stt_provider
    if name not in _PROVIDERS:
        raise ValueError(f"Unknown STT provider '{name}'. Available: {', '.join(_PROVIDERS)}")
    return _PROVIDERS[name]


def describe() -> dict:
    out = {}
    for n, p in _PROVIDERS.items():
        ok, detail = p.available()
        out[n] = {"available": ok, "detail": detail, "selected": n == S.stt_provider}
    out["diarization"] = {"available": diarize_available(), "detail": "pyannote.audio + HF_TOKEN" if not diarize_available() else "enabled"}
    return out
