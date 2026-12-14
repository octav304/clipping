"""Hardware detection and the decisions that depend on it (which llama.cpp build, how many layers on the GPU,
which Whisper device/precision). Detection is separated from decision so the decisions are unit-testable."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from functools import lru_cache

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: never flash a console on Windows


@dataclass
class Gpu:
    name: str
    vram_mb: int
    driver: str = ""


@dataclass
class Hardware:
    os: str
    cpu_name: str
    physical_cores: int
    logical_cores: int
    ram_mb: int
    gpus: list[Gpu] = field(default_factory=list)

    @property
    def best_gpu(self) -> Gpu | None:
        return max(self.gpus, key=lambda g: g.vram_mb, default=None)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["best_gpu"] = asdict(self.best_gpu) if self.best_gpu else None
        return d


def _ram_mb() -> int:
    try:
        import psutil

        return int(psutil.virtual_memory().total / 2**20)
    except Exception:  # noqa: BLE001
        pass
    try:
        if sys.platform == "win32":
            import ctypes

            class MEM(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("total", ctypes.c_ulonglong)] + \
                           [(f"p{i}", ctypes.c_ulonglong) for i in range(5)]

            m = MEM()
            m.l = ctypes.sizeof(MEM)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))  # type: ignore[attr-defined]
            return int(m.total / 2**20)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20
    except Exception:  # noqa: BLE001
        return 0


def _physical_cores() -> int:
    try:
        import psutil

        n = psutil.cpu_count(logical=False)
        if n:
            return int(n)
    except Exception:  # noqa: BLE001
        pass
    logical = os.cpu_count() or 2
    return max(1, logical // 2) if logical >= 4 else logical


def parse_nvidia_smi(out: str) -> list[Gpu]:
    """`nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits`"""
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[1].replace(".", "").isdigit():
            gpus.append(Gpu(parts[0], int(float(parts[1])), parts[2] if len(parts) > 2 else ""))
    return gpus


def _nvidia_gpus() -> list[Gpu]:
    exe = shutil.which("nvidia-smi")
    if not exe and sys.platform == "win32":
        for cand in (r"C:\Windows\System32\nvidia-smi.exe", r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
            if os.path.exists(cand):
                exe = cand
                break
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
        return parse_nvidia_smi(r.stdout) if r.returncode == 0 else []
    except Exception:  # noqa: BLE001
        return []


@lru_cache
def detect() -> Hardware:
    return Hardware(os=f"{platform.system()} {platform.release()}", cpu_name=platform.processor() or platform.machine(),
                    physical_cores=_physical_cores(), logical_cores=os.cpu_count() or 1, ram_mb=_ram_mb(), gpus=_nvidia_gpus())


# ----------------------------------------------------------------------------- decisions
def usable_cuda(hw: Hardware, min_vram_mb: int = 3500) -> Gpu | None:
    g = hw.best_gpu
    return g if g and g.vram_mb >= min_vram_mb else None


def llm_plan(hw: Hardware, *, model_bytes: int, ctx: int, backend: str = "auto", have_cuda_build: bool = True,
             gpu_layers: int = -1, total_layers: int = 48, threads: int = 0) -> dict:
    """How to run a GGUF of `model_bytes`: backend, GPU layers, threads, and warnings. Never promises what won't fit."""
    notes: list[str] = []
    kv_mb = ctx * 0.12  # generous KV-cache + compute buffer estimate for 3–8B models (MB per context token)
    need_mb = model_bytes / 2**20 + kv_mb + 400
    want_cuda = backend in ("auto", "cuda")
    gpu = usable_cuda(hw) if want_cuda else None
    if backend == "cuda" and not gpu:
        notes.append("CUDA was requested but no usable NVIDIA GPU was found — running on the CPU.")
    if gpu and not have_cuda_build:
        notes.append("An NVIDIA GPU was found but this installation has no CUDA build of llama.cpp — running on the CPU.")
        gpu = None
    layers = 0
    chosen = "cpu"
    if gpu:
        chosen = "cuda"
        if gpu_layers >= 0:
            layers = gpu_layers
        elif gpu.vram_mb * 0.9 >= need_mb:
            layers = 999  # everything on the GPU
        else:
            frac = max(0.0, (gpu.vram_mb * 0.85 - kv_mb - 300) / (model_bytes / 2**20))
            layers = int(total_layers * min(1.0, frac))
            notes.append(f"{gpu.name} has {gpu.vram_mb} MB of VRAM; {layers} of {total_layers} layers go to the GPU, the rest run on the CPU.")
            if layers == 0:
                chosen = "cpu"
    ram_needed = need_mb if chosen == "cpu" or layers < total_layers else 600
    if hw.ram_mb and hw.ram_mb < ram_needed * 1.15:
        notes.append(f"This PC has {hw.ram_mb} MB of RAM and the model needs about {int(ram_needed)} MB: analysis may be very slow or fail. "
                     "Close other programs, or use the rule-based mode.")
    th = threads or max(1, hw.physical_cores)
    return {"backend": chosen, "gpu_layers": layers, "threads": th, "ctx": ctx, "need_mb": int(need_mb), "notes": notes,
            "gpu": asdict(gpu) if gpu else None}


def whisper_plan(hw: Hardware, *, device: str = "auto", compute_type: str = "auto") -> dict:
    """faster-whisper device + precision. CTranslate2's CUDA build needs NVIDIA GPU with ≥3.5 GB for large-v3-turbo."""
    gpu = usable_cuda(hw) if device in ("auto", "cuda") else None
    dev = "cuda" if gpu else "cpu"
    if compute_type == "auto":
        compute_type = "float16" if dev == "cuda" else "int8"
    return {"device": dev, "compute_type": compute_type, "cpu_threads": max(1, hw.physical_cores), "gpu": asdict(gpu) if gpu else None}


def add_cuda_dll_dirs() -> list[str]:
    """Windows: make the bundled NVIDIA runtime DLLs (pip packages nvidia-cublas-cu12 / nvidia-cudnn-cu12) loadable by ctranslate2.
    Returns the directories added; empty when none are bundled (Whisper then simply runs on the CPU)."""
    import os
    import sys
    added: list[str] = []
    if os.name != "nt":
        return added
    for base in sys.path:
        root = os.path.join(base, "nvidia")
        if not os.path.isdir(root):
            continue
        for pkg in os.listdir(root):
            d = os.path.join(root, pkg, "bin")
            if os.path.isdir(d) and d not in added:
                os.add_dll_directory(d)
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
                added.append(d)
    return added
