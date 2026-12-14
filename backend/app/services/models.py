"""Locates the AI components that ship inside the installation (models/manifest.json + files).

Nothing here downloads anything. If a component is missing the caller gets a precise, actionable error."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from ..config import get_settings

S = get_settings()


class ModelMissing(RuntimeError):
    pass


def manifest() -> dict[str, Any]:
    p = S.models_dir / "manifest.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def exe_name() -> str:
    return "llama-server.exe" if sys.platform == "win32" else "llama-server"


# ---- whisper
def whisper_dir(name: str | None = None) -> Path | None:
    m = manifest().get("whisper", {})
    name = name or m.get("default")
    ent = (m.get("entries") or {}).get(name or "")
    if not ent:
        return None
    d = S.models_dir / ent["dir"]
    return d if (d / "model.bin").is_file() else None


def resolve_whisper() -> tuple[str, str]:
    """(value for WhisperModel, human description). Honors CLIPFACTORY_WHISPER_MODEL; 'auto' = the bundled model."""
    want = S.whisper_model
    if want and want != "auto":
        if Path(want).is_dir():
            return want, f"folder {want}"
        d = whisper_dir(want)
        if d:
            return str(d), f"bundled '{want}'"
        if S.offline:
            raise ModelMissing(f"Whisper model '{want}' is not bundled and the app is offline. Bundled: {bundled_whisper() or 'none'}.")
        return want, f"'{want}' (downloaded on first use)"
    d = whisper_dir()
    if d:
        return str(d), f"bundled '{manifest()['whisper']['default']}'"
    if S.offline:
        raise ModelMissing(f"The bundled Whisper model is missing from {S.models_dir / 'whisper'}. Reinstall Clip Factory.")
    return "small", "'small' (downloaded on first use)"


def bundled_whisper() -> list[str]:
    ents = (manifest().get("whisper") or {}).get("entries") or {}
    return [k for k in ents if whisper_dir(k)]


# ---- LLM
def llm_file(model_id: str) -> Path | None:
    ent = ((manifest().get("llm") or {}).get("entries") or {}).get(model_id)
    if not ent:
        return None
    f = S.models_dir / "llm" / ent["file"]
    return f if f.is_file() else None


def bundled_llms() -> list[str]:
    m = manifest().get("llm") or {}
    ids = m.get("bundle") or list((m.get("entries") or {}).keys())
    return [i for i in ids if llm_file(i)]


def pick_llm(requested: str = "auto", *, ram_mb: int = 0, vram_mb: int = 0) -> tuple[str, Path, dict]:
    """Choose a bundled LLM. 'auto' prefers the largest bundled model the hardware can run comfortably."""
    m = manifest().get("llm") or {}
    ents = m.get("entries") or {}
    have = bundled_llms()
    if not have:
        raise ModelMissing(f"No language model is installed in {S.models_dir / 'llm'}. Reinstall Clip Factory, or choose another "
                           "provider (rule-based mode needs no model).")
    if requested not in ("auto", "", None):
        if requested not in have:
            raise ModelMissing(f"Language model '{requested}' is not installed. Installed: {', '.join(have)}.")
        return requested, llm_file(requested), ents[requested]  # type: ignore[return-value]

    def fits(i: str) -> bool:
        need = ents[i]["approx_mb"] * 1.25 + 800
        return (vram_mb and vram_mb >= need) or (ram_mb == 0) or ram_mb >= need * 1.1

    ok = [i for i in have if fits(i)] or have
    best = max(ok, key=lambda i: ents[i]["approx_mb"])
    return best, llm_file(best), ents[best]  # type: ignore[return-value]


# ---- llama.cpp
def llama_server(backend: str) -> Path | None:
    cfg = manifest().get("llama_cpp") or {}
    d = S.models_dir / cfg.get("cuda_dir" if backend == "cuda" else "cpu_dir", f"llama/{backend}")
    exe = d / exe_name()
    return exe if exe.is_file() else None


def status() -> dict:
    """Everything the Settings page and the installer test need to know about the bundled AI."""
    m = manifest()
    problems: list[str] = []
    if not m:
        problems.append(f"models/manifest.json not found in {S.models_dir}")
    wh = bundled_whisper()
    ll = bundled_llms()
    if m and not wh:
        problems.append("No Whisper model installed.")
    if m and not ll:
        problems.append("No language model installed.")
    if m and not llama_server("cpu"):
        problems.append("The llama.cpp engine (CPU) is missing.")
    integ = verify()
    problems += integ["problems"]
    return {"manifest": bool(m), "models_dir": str(S.models_dir), "integrity": integ, "whisper": wh, "llm": ll, "llama_cpu": bool(llama_server("cpu")),
            "llama_cuda": bool(llama_server("cuda")), "offline": S.offline, "problems": problems, "ok": bool(m) and not problems}


# ---- integrity (files.sha256.json is written by the installer build)
def verify(deep: bool = False) -> dict:
    """Compare every bundled file with the sizes (and, if deep, SHA-256) recorded when the installer was built."""
    import hashlib

    lock = S.models_dir / "files.sha256.json"
    if not lock.is_file():
        return {"checked": 0, "problems": [], "note": "no integrity list in this installation (development setup)"}
    try:
        want = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked": 0, "problems": ["files.sha256.json is unreadable"]}
    problems = []
    for rel, info in want.items():
        f = S.models_dir / rel
        if not f.is_file():
            problems.append(f"missing: {rel}")
        elif f.stat().st_size != info["size"]:
            problems.append(f"wrong size: {rel}")
        elif deep:
            h = hashlib.sha256()
            with open(f, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 22), b""):
                    h.update(chunk)
            if h.hexdigest() != info["sha256"]:
                problems.append(f"corrupt: {rel}")
    return {"checked": len(want), "problems": problems, "deep": deep}
