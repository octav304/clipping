"""Application configuration. Everything is overridable with env vars (prefix CLIPFACTORY_).

API keys are read from the *backend* environment only and are never sent to the browser.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CLIPFACTORY_",
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        extra="ignore",
    )

    # ---- storage / database -------------------------------------------------
    data_dir: Path = REPO_ROOT / "data"
    database_url: str | None = None  # default: sqlite file inside data_dir

    app_version: str = "1.1.0"
    api_token: str | None = None  # desktop build: every request must carry this per-launch secret (header or cookie)

    # ---- server -------------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    static_dir: Path = BACKEND_ROOT / "static"

    # ---- binaries -----------------------------------------------------------
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    ytdlp_bin: str = "yt-dlp"

    # ---- bundled offline AI (desktop build) -----------------------------------
    # models_dir holds manifest.json, whisper/<model>/, llm/<file>.gguf and llama/{cpu,cuda}/llama-server(.exe)
    models_dir: Path = REPO_ROOT / "models"
    offline: bool = False  # True = never contact the internet (cloud providers are refused, no model downloads)

    # ---- job concurrency ----------------------------------------------------
    render_concurrency: int = Field(2, ge=1, le=32)
    transcribe_concurrency: int = Field(1, ge=1, le=8)
    analyze_concurrency: int = Field(2, ge=1, le=8)
    io_concurrency: int = Field(2, ge=1, le=16)  # ingest, proxy, import, export
    ffmpeg_threads: int = Field(0, ge=0)  # 0 = ffmpeg decides

    # ---- speech to text -----------------------------------------------------
    stt_provider: str = "faster-whisper"  # faster-whisper | openai
    whisper_model: str = "auto"  # auto (= the bundled model, else "small") | tiny|base|small|medium|large-v3|large-v3-turbo | a folder
    whisper_device: str = "auto"  # auto (NVIDIA GPU if usable, else CPU) | cpu | cuda
    whisper_compute_type: str = "auto"  # auto (float16 on GPU, int8 on CPU) | int8 | float16 | ...
    openai_stt_model: str = "whisper-1"

    # ---- LLM (moment detection) --------------------------------------------
    # "auto" = anthropic if ANTHROPIC_API_KEY is set, else openai if OPENAI_API_KEY is set,
    # else analysis fails with a clear error. "rules" must be chosen explicitly.
    llm_provider: str = "auto"  # auto | local | anthropic | openai | rules
    anthropic_api_key: str | None = Field(None, validation_alias="ANTHROPIC_API_KEY")
    anthropic_model: str = "claude-sonnet-5-5"
    openai_api_key: str | None = Field(None, validation_alias="OPENAI_API_KEY")
    openai_base_url: str | None = Field(None, validation_alias="OPENAI_BASE_URL")
    openai_model: str = "gpt-4.1"
    llm_window_minutes: float = 12.0
    llm_window_overlap_minutes: float = 1.5
    llm_concurrency: int = 3
    llm_second_pass: bool = True  # re-rank the best candidates with a second, listwise LLM call

    # ---- bundled local LLM (llama.cpp server) --------------------------------
    local_llm: str = "auto"  # auto (hardware picks among bundled models) | a model id from models/manifest.json
    local_llm_backend: str = "auto"  # auto | cpu | cuda
    local_llm_ctx: int = 0  # 0 = the model's value from the manifest
    local_llm_gpu_layers: int = -1  # -1 = decided from detected VRAM
    local_llm_threads: int = 0  # 0 = physical cores
    local_llm_idle_seconds: int = 600  # unload the model after this long without requests (frees RAM/VRAM)
    local_llm_window_minutes: float = 7.0  # small models do better with shorter sections
    local_llm_window_overlap_minutes: float = 2.0

    # ---- optional diarization ----------------------------------------------
    hf_token: str | None = Field(None, validation_alias="HF_TOKEN")

    # ---- misc ---------------------------------------------------------------
    max_upload_bytes: int = 50 * 1024**3
    local_import_roots: str = ""  # comma separated allow-list for "import by server path"; empty = any readable file

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'clipfactory.db').as_posix()}"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def storage_dir(self) -> Path:
        return self.data_dir / "storage"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.tmp_dir.mkdir(parents=True, exist_ok=True)
    s.storage_dir.mkdir(parents=True, exist_ok=True)
    return s
