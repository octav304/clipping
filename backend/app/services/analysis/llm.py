"""LLM provider adapters. No silent fallbacks: if no provider is configured, callers get LLMUnavailable."""
from __future__ import annotations

import json
from typing import Any

from ...config import get_settings
from .. import models

S = get_settings()


from .llm_errors import LLMUnavailable  # noqa: E402,F401  (re-exported: defined separately to avoid an import cycle with local_llm)


CLOUD = ("anthropic", "openai")


def local_available() -> bool:
    return bool(models.bundled_llms()) and bool(models.llama_server("cpu") or models.llama_server("cuda"))


def resolve_name(requested: str | None = None) -> str:
    name = (requested or S.llm_provider or "auto").lower()
    if name == "auto":
        if not S.offline and S.anthropic_api_key:
            return "anthropic"
        if not S.offline and S.openai_api_key:
            return "openai"
        if local_available():
            return "local"
        raise LLMUnavailable(
            "No language model is available for moment detection. The bundled local model was not found; set ANTHROPIC_API_KEY or "
            "OPENAI_API_KEY in your .env file (see .env.example), or explicitly choose the lower-quality rule-based mode with "
            "CLIPFACTORY_LLM_PROVIDER=rules."
        )
    if name in CLOUD and S.offline:
        raise LLMUnavailable(f"The cloud provider '{name}' is disabled because Clip Factory is running in offline mode.")
    if name == "anthropic" and not S.anthropic_api_key:
        raise LLMUnavailable("LLM provider 'anthropic' selected but ANTHROPIC_API_KEY is not set.")
    if name == "openai" and not S.openai_api_key:
        raise LLMUnavailable("LLM provider 'openai' selected but OPENAI_API_KEY is not set.")
    if name == "local" and not local_available():
        raise LLMUnavailable("The bundled local language model or its engine is missing (" + "; ".join(models.status()["problems"] or ["unknown"]) +
                             "). Reinstall Clip Factory.")
    if name not in ("anthropic", "openai", "rules", "local"):
        raise LLMUnavailable(f"Unknown LLM provider '{name}'. Use auto, local, anthropic, openai or rules.")
    return name


def window_params(provider: str) -> tuple[float, float]:
    """(window minutes, overlap minutes): local small models get shorter sections, with generous overlap to keep context."""
    if provider == "local":
        return S.local_llm_window_minutes, S.local_llm_window_overlap_minutes
    return S.llm_window_minutes, S.llm_window_overlap_minutes


def concurrency(provider: str) -> int:
    return 1 if provider == "local" else max(1, S.llm_concurrency)


def describe() -> dict:
    st = models.status()
    out: dict[str, Any] = {
        "configured": S.llm_provider,
        "local": {"available": local_available(), "models": st["llm"], "gpu_build": st["llama_cuda"],
                  "detail": "Bundled, runs fully offline on this PC." if local_available() else "; ".join(st["problems"]) or "not installed"},
        "anthropic": {"available": bool(S.anthropic_api_key) and not S.offline, "model": S.anthropic_model},
        "openai": {"available": bool(S.openai_api_key) and not S.offline, "model": S.openai_model, "base_url": S.openai_base_url},
        "rules": {"available": True, "detail": "Rule-based, no LLM. Lower quality. Must be selected explicitly."},
    }
    try:
        out["active"] = resolve_name()
    except LLMUnavailable as e:
        out["active"], out["problem"] = None, str(e)
    return out


class AnthropicLLM:
    name = "anthropic"

    def __init__(self):
        import anthropic

        self.client = anthropic.Anthropic(api_key=S.anthropic_api_key)
        self.model = S.anthropic_model

    def complete_json(self, system: str, user: str, tool_name: str, tool_desc: str, schema: dict) -> dict:
        try:
            r = self.client.messages.create(
                model=self.model, max_tokens=8000, system=system,
                messages=[{"role": "user", "content": user}],
                tools=[{"name": tool_name, "description": tool_desc, "input_schema": schema}],
                tool_choice={"type": "tool", "name": tool_name},
            )
        except Exception as e:  # noqa: BLE001
            raise LLMUnavailable(f"Anthropic request failed: {e}") from e
        for b in r.content:
            if getattr(b, "type", "") == "tool_use":
                return dict(b.input)
        raise LLMUnavailable("The model returned no structured answer.")


class OpenAILLM:
    name = "openai"

    def __init__(self):
        from openai import OpenAI

        self.client = OpenAI(api_key=S.openai_api_key, base_url=S.openai_base_url)
        self.model = S.openai_model

    def complete_json(self, system: str, user: str, tool_name: str, tool_desc: str, schema: dict) -> dict:
        sys2 = system + "\n\nReply with ONE JSON object only, matching this JSON schema:\n" + json.dumps(schema)
        try:
            r = self.client.chat.completions.create(
                model=self.model, response_format={"type": "json_object"},
                messages=[{"role": "system", "content": sys2}, {"role": "user", "content": user}],
            )
            return json.loads(r.choices[0].message.content or "{}")
        except json.JSONDecodeError as e:
            raise LLMUnavailable(f"The model returned invalid JSON: {e}") from e
        except Exception as e:  # noqa: BLE001
            raise LLMUnavailable(f"OpenAI request failed: {e}") from e


def get_llm(name: str):
    if name == "local":
        from .local_llm import LocalLLM

        return LocalLLM()
    return AnthropicLLM() if name == "anthropic" else OpenAILLM()
