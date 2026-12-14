"""Bundled offline LLM: a private llama.cpp server (llama-server) started on demand on 127.0.0.1.

* The right build (CPU or CUDA) and the number of GPU layers come from hardware detection.
* Output is constrained to the JSON schema with llama.cpp's grammar sampling, so small models cannot return malformed JSON.
* The model is unloaded after a period of inactivity and stopped when the app exits.
* Nothing here talks to the internet; the server is bound to loopback and protected by a random API key."""
from __future__ import annotations

import atexit
import json
import logging
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from ...config import get_settings
from .. import hardware, models
from .llm_errors import LLMUnavailable

S = get_settings()
log = logging.getLogger("clipfactory.llm")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LlamaServer:
    """One shared server process; thread-safe; restarts itself if it died."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self.port = 0
        self.key = ""
        self.model_id = ""
        self.plan: dict[str, Any] = {}
        self._last_use = 0.0
        self._watch: threading.Thread | None = None
        self._log_fh = None
        atexit.register(self.stop)

    # ------------------------------------------------------------ lifecycle
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ensure(self, on_status=None) -> None:
        with self._lock:
            self._last_use = time.time()
            if self.alive():
                return
            self._start(on_status)

    def _start(self, on_status) -> None:
        hw = hardware.detect()
        vram = hw.best_gpu.vram_mb if hw.best_gpu else 0
        try:
            model_id, gguf, ent = models.pick_llm(S.local_llm, ram_mb=hw.ram_mb, vram_mb=vram)
        except models.ModelMissing as e:
            raise LLMUnavailable(str(e)) from e
        ctx = S.local_llm_ctx or int(ent.get("ctx", 8192))
        plan = hardware.llm_plan(hw, model_bytes=gguf.stat().st_size, ctx=ctx, backend=S.local_llm_backend,
                                 have_cuda_build=bool(models.llama_server("cuda")), gpu_layers=S.local_llm_gpu_layers,
                                 total_layers=int(ent.get("layers", 40)), threads=S.local_llm_threads)
        exe = models.llama_server(plan["backend"]) or models.llama_server("cpu")
        if not exe:
            raise LLMUnavailable(f"The llama.cpp engine is missing from {S.models_dir / 'llama'}. Reinstall Clip Factory.")
        if exe != models.llama_server(plan["backend"]):
            plan["backend"], plan["gpu_layers"] = "cpu", 0
        self.port, self.key, self.model_id, self.plan = _free_port(), secrets.token_urlsafe(24), model_id, plan
        for n in plan["notes"]:
            log.warning("local LLM: %s", n)
        cmd = [str(exe), "-m", str(gguf), "--host", "127.0.0.1", "--port", str(self.port), "-c", str(ctx), "-t", str(plan["threads"]),
               "-ngl", str(plan["gpu_layers"]), "--parallel", "1", "--api-key", self.key]
        logdir = S.data_dir / "logs"
        logdir.mkdir(parents=True, exist_ok=True)
        self._log_fh = open(logdir / "llama-server.log", "ab", buffering=0)
        env = dict(os.environ, PATH=str(exe.parent) + os.pathsep + os.environ.get("PATH", ""))
        if on_status:
            on_status(f"Loading {model_id} ({plan['backend'].upper()}"
                      + (f", {plan['gpu']['name']}" if plan.get("gpu") and plan["backend"] == "cuda" else "") + ")…")
        log.info("starting llama-server: %s", " ".join(cmd[:3]) + " …")
        self._proc = subprocess.Popen(cmd, stdout=self._log_fh, stderr=self._log_fh, stdin=subprocess.DEVNULL, env=env,
                                      cwd=str(exe.parent), creationflags=hardware.NO_WINDOW)
        deadline = time.time() + 600  # large models read from a slow disk can take minutes the first time
        with httpx.Client(timeout=5) as c:
            while time.time() < deadline:
                if self._proc.poll() is not None:
                    tail = self._tail_log()
                    self._proc = None
                    raise LLMUnavailable(f"The local AI engine stopped while loading the model (exit code unknown). Details: {tail}")
                try:
                    r = c.get(f"http://127.0.0.1:{self.port}/health", headers={"Authorization": f"Bearer {self.key}"})
                    if r.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.5)
            else:
                self.stop()
                raise LLMUnavailable("The local AI engine did not become ready within 10 minutes.")
        if S.local_llm_idle_seconds > 0 and (self._watch is None or not self._watch.is_alive()):
            self._watch = threading.Thread(target=self._idle_loop, daemon=True, name="llama-idle")
            self._watch.start()

    def _tail_log(self, n: int = 600) -> str:
        try:
            p = S.data_dir / "logs" / "llama-server.log"
            return p.read_bytes()[-n:].decode("utf-8", "replace").strip().replace("\n", " | ")
        except OSError:
            return "(no log)"

    def _idle_loop(self) -> None:
        while True:
            time.sleep(15)
            with self._lock:
                if not self.alive():
                    return
                if time.time() - self._last_use > S.local_llm_idle_seconds:
                    log.info("unloading local LLM after %ss idle", S.local_llm_idle_seconds)
                    self.stop()
                    return

    def stop(self) -> None:
        with self._lock:
            p, self._proc = self._proc, None
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(8)
                except subprocess.TimeoutExpired:
                    p.kill()
            if self._log_fh:
                self._log_fh.close()
                self._log_fh = None

    # ------------------------------------------------------------ requests
    def chat_json(self, system: str, user: str, schema: dict, max_tokens: int = 3500, timeout: float = 1800) -> tuple[str, str]:
        self.ensure()
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2, "top_p": 0.9, "seed": 7, "max_tokens": max_tokens, "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
        }
        try:
            r = httpx.post(f"http://127.0.0.1:{self.port}/v1/chat/completions", json=body, timeout=timeout,
                           headers={"Authorization": f"Bearer {self.key}"})
        except httpx.HTTPError as e:
            self.stop()  # a dead/hung server must not poison the next request
            raise LLMUnavailable(f"The local AI engine did not answer: {e}") from e
        self._last_use = time.time()
        if r.status_code != 200:
            raise LLMUnavailable(f"The local AI engine returned HTTP {r.status_code}: {r.text[:300]}")
        ch = r.json()["choices"][0]
        return ch["message"].get("content") or "", ch.get("finish_reason", "")


SERVER = LlamaServer()


class LocalLLM:
    name = "local"

    def __init__(self) -> None:
        SERVER.ensure()
        self.model = SERVER.model_id

    def complete_json(self, system: str, user: str, tool_name: str, tool_desc: str, schema: dict) -> dict:
        text, finish = SERVER.chat_json(system, user, schema)
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            why = "ran out of output space" if finish == "length" else "returned invalid JSON"
            raise LLMUnavailable(f"The local model {why}: {e}") from e


def shutdown() -> None:
    SERVER.stop()
