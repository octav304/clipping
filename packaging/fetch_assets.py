#!/usr/bin/env python3
"""Downloads the third-party components that go into the installer and writes models/files.sha256.json.

Used by the Windows build workflow and by the benchmark workflow. Everything is verified (size + SHA-256 recorded) so the installed
application can later prove that its AI components are intact. Needs network access; the installed application never does.

  python fetch_assets.py --models-dir ../models --target win   --parts llama,llm,whisper [--llm gemma-3-4b-it] [--llama-tag b6500]
  python fetch_assets.py --models-dir ../models --target linux --parts llama
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ASSET_PATTERNS = {
    # first match wins; every pattern is tried against every asset name of the release
    ("win", "cpu"): [r"bin-win-cpu-x64\.zip$", r"bin-win-avx2-x64\.zip$", r"bin-win-noavx-x64\.zip$"],
    ("win", "cuda"): [r"bin-win-cuda-12\.[0-9]+-x64\.zip$", r"bin-win-cuda-cu12\.[0-9.]+-x64\.zip$", r"bin-win-cuda-[0-9.]+-x64\.zip$"],
    ("win", "cudart"): [r"^cudart-llama-bin-win-cuda-12\.[0-9]+-x64\.zip$", r"^cudart-llama-bin-win-cu12\.[0-9.]+-x64\.zip$"],
    ("linux", "cpu"): [r"bin-ubuntu-x64\.zip$", r"bin-ubuntu-x64\.tar\.gz$"],
}


class FetchError(RuntimeError):
    pass


def pick_asset(names: list[str], target: str, kind: str) -> str:
    for pat in ASSET_PATTERNS[(target, kind)]:
        hits = sorted(n for n in names if re.search(pat, n))
        if hits:
            return hits[-1]
    raise FetchError(f"No llama.cpp release asset for {target}/{kind}. Looked for {ASSET_PATTERNS[(target, kind)]}. "
                     f"Release assets were: {', '.join(sorted(names))[:1500]}")


def _gh(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "clipfactory-build"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "clipfactory-build"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def extract_flat(archive: Path, dest: Path, exe: str, libs_only: bool = False) -> Path:
    """Extract a llama.cpp archive so that `exe` and its DLLs/.so files sit directly in dest (zips nest them under build/bin)."""
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as z:
                for m in z.namelist():  # reject path traversal
                    if Path(m).is_absolute() or ".." in Path(m).parts:
                        raise FetchError(f"unsafe path in archive: {m}")
                z.extractall(tmp)
        else:
            import tarfile
            with tarfile.open(archive) as z:
                z.extractall(tmp, filter="data")
        if libs_only:   # e.g. the CUDA runtime zip: just DLLs, merged next to the engine
            files = [p for p in tmp.rglob("*") if p.is_file()]
            if not files:
                raise FetchError(f"{archive.name} is empty")
            for p in files:
                shutil.copy2(p, dest / p.name)
            return dest
        found = next((p for p in tmp.rglob(exe)), None)
        if not found:
            raise FetchError(f"{exe} not found inside {archive.name}")
        for p in found.parent.iterdir():
            if p.is_file():
                shutil.copy2(p, dest / p.name)
    return dest / exe


def find_release(tag: str | None, target: str, want_cuda: bool) -> dict:
    """The newest llama.cpp release that really contains the files we need. "latest" is not trusted: it can be a pointer/nightly
    release without binaries, so recent releases are scanned in order. Explain what was seen if nothing fits."""
    base = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
    if tag and tag != "latest":
        return _gh(f"{base}/tags/{tag}")
    seen = []
    for rel in _gh(f"{base}?per_page=40"):
        if rel.get("draft"):
            continue
        names = [a["name"] for a in rel.get("assets", [])]
        seen.append(f"{rel['tag_name']}({len(names)})")
        try:
            kinds = ["cpu"] + (["cuda", "cudart"] if want_cuda and target == "win" else [])
            for k in kinds:
                pick_asset(names, target, k)
            return rel
        except FetchError:
            continue
    sample = []
    for rel in _gh(f"{base}?per_page=5"):
        sample.append(f"{rel['tag_name']}: " + ", ".join(a["name"] for a in rel.get("assets", []))[:700])
    raise FetchError("No recent llama.cpp release has the needed " + target + " files. Releases scanned: " + ", ".join(seen) + ". Newest assets: " + " | ".join(sample))


def fetch_llama(models_dir: Path, target: str, tag: str | None, want_cuda: bool) -> dict:
    rel = find_release(tag, target, want_cuda)
    names = [a["name"] for a in rel["assets"]]
    urls = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    exe = "llama-server.exe" if target == "win" else "llama-server"
    out = {"tag": rel["tag_name"]}
    jobs = [("cpu", models_dir / "llama" / "cpu", ["cpu"])]
    if want_cuda and target == "win":
        jobs.append(("cuda", models_dir / "llama" / "cuda", ["cuda", "cudart"]))
    with tempfile.TemporaryDirectory() as t:
        for backend, dest, kinds in jobs:
            if dest.exists():
                shutil.rmtree(dest)
            for kind in kinds:   # engine first, then (for CUDA) the runtime DLLs merged into the same folder
                name = pick_asset(names, target, kind)
                print(f"[llama.cpp {rel['tag_name']}] {backend}: {name}", flush=True)
                arc = Path(t) / name
                download(urls[name], arc)
                extract_flat(arc, dest, exe, libs_only=(kind == "cudart"))
            if not (dest / exe).is_file():
                raise FetchError(f"{dest / exe} missing after extraction")
            out[backend] = name
    return out


def fetch_llm(models_dir: Path, manifest: dict, ids: list[str]) -> list[str]:
    from huggingface_hub import hf_hub_download

    ents = manifest["llm"]["entries"]
    for i in ids:
        if i not in ents:
            raise FetchError(f"Unknown LLM '{i}'. Known: {', '.join(ents)}")
        e = ents[i]
        if "NON-COMMERCIAL" in e.get("license", "").upper() and not os.environ.get("ALLOW_NONCOMMERCIAL_MODELS"):
            raise FetchError(f"Model '{i}' has a non-commercial license ({e['license']}). Set ALLOW_NONCOMMERCIAL_MODELS=1 only for benchmarking, never for a release.")
        print(f"[llm] {i}: {e['repo']}/{e['file']}", flush=True)
        hf_hub_download(repo_id=e["repo"], filename=e["file"], local_dir=str(models_dir / "llm"))
    return ids


def fetch_whisper(models_dir: Path, manifest: dict, ids: list[str]) -> list[str]:
    from faster_whisper.utils import download_model

    for i in ids:
        ent = manifest["whisper"]["entries"][i]
        dest = models_dir / ent["dir"]
        print(f"[whisper] {i} -> {dest}", flush=True)
        download_model(i, output_dir=str(dest))
        for junk in (dest / ".cache",):
            shutil.rmtree(junk, ignore_errors=True)
    return ids


def write_lock(models_dir: Path) -> dict:
    lock = {}
    for p in sorted(models_dir.rglob("*")):
        if p.is_file() and p.name not in ("files.sha256.json",) and "llama" not in p.relative_to(models_dir).parts[:1]:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 22), b""):
                    h.update(chunk)
            lock[p.relative_to(models_dir).as_posix()] = {"size": p.stat().st_size, "sha256": h.hexdigest()}
    (models_dir / "files.sha256.json").write_text(json.dumps(lock, indent=1), encoding="utf-8")
    return lock


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models-dir", required=True, type=Path)
    ap.add_argument("--target", choices=["win", "linux"], required=True)
    ap.add_argument("--parts", default="llama,llm,whisper")
    ap.add_argument("--llm", default="", help="comma list of LLM ids; default = manifest llm.bundle")
    ap.add_argument("--whisper", default="", help="comma list; default = manifest whisper.default")
    ap.add_argument("--llama-tag", default="latest")
    ap.add_argument("--no-cuda", action="store_true")
    a = ap.parse_args()
    md = a.models_dir.resolve()
    manifest = json.loads((md / "manifest.json").read_text(encoding="utf-8"))
    parts = {p.strip() for p in a.parts.split(",") if p.strip()}
    summary: dict = {}
    try:
        if "llama" in parts:
            summary["llama"] = fetch_llama(md, a.target, a.llama_tag, not a.no_cuda)
        if "llm" in parts:
            ids = [x for x in a.llm.split(",") if x] or manifest["llm"].get("bundle") or [manifest["llm"]["default"]]
            summary["llm"] = fetch_llm(md, manifest, ids)
        if "whisper" in parts:
            ids = [x for x in a.whisper.split(",") if x] or [manifest["whisper"]["default"]]
            summary["whisper"] = fetch_whisper(md, manifest, ids)
    except FetchError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    lock = write_lock(md)
    summary["files"] = len(lock)
    summary["bytes"] = sum(v["size"] for v in lock.values())
    (md / "build-info.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
