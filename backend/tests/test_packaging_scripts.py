"""The build-time helper that fetches components: asset selection, safe extraction, integrity list (no network)."""
from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("fetch_assets", Path(__file__).resolve().parents[2] / "packaging" / "fetch_assets.py")
fa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fa)

NEW = ["llama-b6500-bin-win-cpu-x64.zip", "llama-b6500-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip",
       "llama-b6500-bin-ubuntu-x64.zip", "llama-b6500-bin-macos-arm64.zip", "llama-b6500-bin-win-vulkan-x64.zip"]
OLD = ["llama-b4500-bin-win-avx2-x64.zip", "llama-b4500-bin-win-cuda-cu12.2.0-x64.zip", "cudart-llama-bin-win-cu12.2.0-x64.zip"]


def test_asset_choice_for_current_and_older_release_naming():
    assert fa.pick_asset(NEW, "win", "cpu").endswith("win-cpu-x64.zip")
    assert "cuda-12.4" in fa.pick_asset(NEW, "win", "cuda") and fa.pick_asset(NEW, "win", "cudart").startswith("cudart")
    assert fa.pick_asset(NEW, "linux", "cpu").endswith("ubuntu-x64.zip")
    assert "avx2" in fa.pick_asset(OLD, "win", "cpu") and "cu12" in fa.pick_asset(OLD, "win", "cuda")


def test_missing_asset_fails_loudly_with_what_exists():
    with pytest.raises(fa.FetchError, match="Release assets were"):
        fa.pick_asset(["something-else.zip"], "win", "cpu")


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)


def test_extract_flat_puts_exe_and_dlls_together(tmp_path):
    make_zip(tmp_path / "a.zip", {"build/bin/llama-server.exe": b"exe", "build/bin/ggml.dll": b"dll", "build/bin/sub/x.txt": b"no", "README": b"r"})
    exe = fa.extract_flat(tmp_path / "a.zip", tmp_path / "out", "llama-server.exe")
    assert exe.read_bytes() == b"exe" and (tmp_path / "out" / "ggml.dll").exists() and not (tmp_path / "out" / "README").exists()


def test_extract_rejects_path_traversal(tmp_path):
    make_zip(tmp_path / "evil.zip", {"../evil.exe": b"x", "llama-server.exe": b"y"})
    with pytest.raises(fa.FetchError, match="unsafe path"):
        fa.extract_flat(tmp_path / "evil.zip", tmp_path / "out", "llama-server.exe")


def test_archive_without_the_server_is_an_error(tmp_path):
    make_zip(tmp_path / "e.zip", {"a.txt": b"x"})
    with pytest.raises(fa.FetchError, match="not found inside"):
        fa.extract_flat(tmp_path / "e.zip", tmp_path / "out", "llama-server.exe")


def test_integrity_list_is_written_and_verified_by_the_app(tmp_path, monkeypatch):
    md = tmp_path / "models"
    (md / "llm").mkdir(parents=True)
    (md / "llama" / "cpu").mkdir(parents=True)
    (md / "llm" / "m.gguf").write_bytes(b"hello world")
    (md / "llama" / "cpu" / "llama-server.exe").write_bytes(b"exe")
    lock = fa.write_lock(md)
    assert list(lock) == ["llm/m.gguf"]                    # engine binaries are not model files
    from app.config import get_settings
    from app.services import models
    monkeypatch.setattr(get_settings(), "models_dir", md)
    assert models.verify(deep=True)["problems"] == []
    (md / "llm" / "m.gguf").write_bytes(b"hello_world")      # same size, different content
    assert models.verify()["problems"] == [] and "corrupt: llm/m.gguf" in models.verify(deep=True)["problems"]
    (md / "llm" / "m.gguf").write_bytes(b"short")
    assert "wrong size: llm/m.gguf" in models.verify()["problems"]
    (md / "llm" / "m.gguf").unlink()
    assert "missing: llm/m.gguf" in models.verify()["problems"]


def test_dll_only_runtime_archive_merges_next_to_the_engine(tmp_path):
    engine = tmp_path / "engine.zip"
    with zipfile.ZipFile(engine, "w") as z:
        z.writestr("build/bin/llama-server.exe", b"exe")
        z.writestr("build/bin/ggml-cuda.dll", b"dll1")
    rt = tmp_path / "cudart.zip"
    with zipfile.ZipFile(rt, "w") as z:                      # the real cudart archive holds only DLLs, no llama-server.exe
        z.writestr("cudart64_12.dll", b"dll2")
        z.writestr("cublas64_12.dll", b"dll3")
    dest = tmp_path / "cuda"
    fa.extract_flat(engine, dest, "llama-server.exe")
    with pytest.raises(fa.FetchError):
        fa.extract_flat(rt, tmp_path / "other", "llama-server.exe")   # an engine archive without the exe is still an error
    fa.extract_flat(rt, dest, "llama-server.exe", libs_only=True)
    assert sorted(p.name for p in dest.iterdir()) == ["cublas64_12.dll", "cudart64_12.dll", "ggml-cuda.dll", "llama-server.exe"]
