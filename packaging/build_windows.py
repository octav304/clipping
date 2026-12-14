#!/usr/bin/env python3
"""Builds the Windows installer. Runs on a Windows machine (the GitHub Actions workflow does this); needs network access, Python 3.12,
Node.js 22+, and Inno Setup 6 (iscc.exe) on PATH.

    python packaging/build_windows.py --work D:\\cf-build --out D:\\cf-out [--no-cuda-whisper] [--llm gemma-3-4b-it] [--update-feed URL]

Result in --out:
    ClipFactory-Setup.exe + ClipFactory-Setup-1.bin ... (the full, multi-part installer)
    ClipFactory-Update-<version>.exe                    (app-only installer used for automatic updates)
    latest.json                                         (update feed entry for that release)
    SHA256SUMS.txt, build-manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY_EMBED_VERSION = "3.12.8"
PY_EMBED_URL = f"https://www.python.org/ftp/python/{PY_EMBED_VERSION}/python-{PY_EMBED_VERSION}-embed-amd64.zip"
FFMPEG_RELEASE_API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
FFMPEG_ASSET_RE = re.compile(r"^ffmpeg-n\d+\.\d+-latest-win64-gpl-\d+\.\d+\.zip$")


def log(*a):
    print("[build]", *a, flush=True)


def run(cmd, **kw):
    log("$", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def http_get(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "clipfactory-build"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------------------ pure helpers (unit-tested)
def patch_pth(text: str) -> str:
    """Embedded Python ignores PYTHONPATH and the current directory; its search path is the ._pth file. Add our packages and backend."""
    lines = [l for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
    out = []
    for l in lines:
        if l.strip() == "import site":
            continue
        out.append(l)
    for extra in (".", "Lib\\site-packages", "..\\backend"):
        if extra not in out:
            out.append(extra)
    out.append("import site")
    return "\n".join(out) + "\n"


def pick_ffmpeg_asset(assets: list[dict]) -> dict:
    hits = [a for a in assets if FFMPEG_ASSET_RE.match(a["name"])]
    if not hits:
        raise SystemExit("No suitable FFmpeg build in the BtbN release. Assets: " + ", ".join(a["name"] for a in assets)[:800])
    return sorted(hits, key=lambda a: a["name"])[-1]


def write_notices(dest: Path, manifest: dict, extra_cuda: bool) -> None:
    llm = manifest["llm"]["default"]
    m = manifest["llm"]["entries"][llm]
    lines = [
        "CLIP FACTORY — THIRD-PARTY SOFTWARE AND MODEL NOTICES", "=" * 60, "",
        "Clip Factory bundles the components below. They run locally; nothing is sent anywhere.", "",
        f"* Language model for moment detection: {llm}",
        f"    Source: {m.get('repo')} / {m.get('file')}",
        f"    Licence: {m.get('license', 'see the model card')}",
        f"    {m.get('license_note', '')}".rstrip(), "",
        "* Speech recognition: OpenAI Whisper large-v3-turbo, converted by CTranslate2 (Systran/faster-whisper). MIT licence.",
        "* llama.cpp (ggml-org/llama.cpp): MIT licence.",
        "* FFmpeg (BtbN/FFmpeg-Builds, GPL build with libx264, libx265, libvpx, libass): GPL v3. FFmpeg source: https://ffmpeg.org/download.html",
        "  FFmpeg runs as a separate program (ffmpeg.exe / ffprobe.exe) in the 'ffmpeg' folder; you may replace it with your own build.",
        "* Python (python.org embeddable distribution): PSF licence.",
        "* Python packages (see python\\Lib\\site-packages\\*.dist-info for each licence): FastAPI, Uvicorn, SQLAlchemy, Pydantic, httpx, NumPy,",
        "  OpenCV (Apache-2.0), faster-whisper (MIT), CTranslate2 (MIT), ONNX Runtime (MIT), PyAV (BSD), huggingface_hub (Apache-2.0).",
        "* Electron / Chromium: MIT and BSD-style licences (see LICENSES.chromium.html and LICENSE in this folder).",
        "* Face detector (OpenCV Haar cascades): Apache-2.0 / BSD.",
        "* Fonts (Inter, Montserrat): SIL Open Font License 1.1 (see backend\\assets\\fonts).",
    ]
    if "gemma" in llm.lower():
        lines += ["", "  Gemma is provided under and subject to the Gemma Terms of Use: https://ai.google.dev/gemma/terms",
                  "  and the Gemma Prohibited Use Policy: https://ai.google.dev/gemma/prohibited_use_policy . By using Clip Factory you agree to",
                  "  those terms for the bundled model. Outputs are generated locally; Clip Factory does not claim any rights in them.", ""]
    if extra_cuda:
        lines.append("* NVIDIA cuBLAS and cuDNN runtime libraries (pip packages nvidia-cublas-cu12, nvidia-cudnn-cu12) and CUDA runtime DLLs: "
                     "redistributed under the NVIDIA CUDA / cuDNN licence agreements, used only for optional GPU acceleration.")
    dest.write_text("\n".join(l for l in lines) + "\n", encoding="utf-8")


def latest_json(version: str, update_exe: Path, base_url: str, requires_full: bool = False, page_url: str = "") -> dict:
    return {
        "version": version,
        "notes": f"Clip Factory {version}",
        "url": f"{base_url.rstrip('/')}/{update_exe.name}" if base_url else update_exe.name,
        "sha256": sha256(update_exe),
        "size": update_exe.stat().st_size,
        "requiresFullInstall": requires_full,
        "pageUrl": page_url,
    }


# ----------------------------------------------------------------------------------------------------------------------------- steps
def build_ui(work: Path) -> Path:
    fe = ROOT / "frontend"
    run(["npm", "ci"], cwd=fe, shell=True)
    run(["npm", "run", "build"], cwd=fe, shell=True)
    out = work / "stage" / "ui"
    shutil.copytree(fe / "out", out, dirs_exist_ok=True)
    if not (out / "index.html").exists():
        raise SystemExit("frontend build produced no index.html")
    return out


def build_python(work: Path, cuda_whisper: bool) -> Path:
    py = work / "stage" / "python"
    zpath = work / "dl" / Path(PY_EMBED_URL).name
    if not zpath.exists():
        log("downloading", PY_EMBED_URL)
        http_get(PY_EMBED_URL, zpath)
    py.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(py)
    pth = next(py.glob("python*._pth"))
    pth.write_text(patch_pth(pth.read_text()))
    site = py / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    # the runner's Python 3.12 is only used as the installer; wheels are chosen for the embedded one
    base = [sys.executable, "-m", "pip", "install", "--target", site, "--only-binary=:all:", "--no-warn-script-location",
            "--platform", "win_amd64", "--python-version", "3.12", "--implementation", "cp", "--abi", "cp312", "--upgrade"]
    run(base + ["-r", ROOT / "backend" / "requirements-desktop.txt"])
    if cuda_whisper:
        run(base + ["-r", ROOT / "packaging" / "requirements-cuda-whisper.txt"])
    for junk in site.rglob("__pycache__"):
        shutil.rmtree(junk, ignore_errors=True)
    for d in ("pip", "setuptools", "wheel", "_distutils_hack"):
        shutil.rmtree(site / d, ignore_errors=True)
    # Pre-compile so the first start does not spend a minute compiling (the install folder may be read-only afterwards)
    run([sys.executable, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", site])
    return py


def build_backend(work: Path) -> Path:
    dest = work / "stage" / "backend"
    shutil.copytree(ROOT / "backend" / "app", dest / "app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"), dirs_exist_ok=True)
    shutil.copytree(ROOT / "backend" / "assets", dest / "assets", ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    shutil.copy2(ROOT / "backend" / "requirements-desktop.txt", dest / "requirements.txt")
    return dest


def build_ffmpeg(work: Path) -> Path:
    dest = work / "stage" / "ffmpeg"
    dest.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(FFMPEG_RELEASE_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "clipfactory-build",
                                                              **({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        asset = pick_ffmpeg_asset(json.load(r)["assets"])
    zpath = work / "dl" / asset["name"]
    log("downloading", asset["name"])
    http_get(asset["browser_download_url"], zpath)
    with zipfile.ZipFile(zpath) as z:
        for n in z.namelist():
            base = n.rsplit("/", 1)[-1]
            if base in ("ffmpeg.exe", "ffprobe.exe") or base.upper().startswith("LICENSE"):
                (dest / base).write_bytes(z.read(n))
    for need in ("ffmpeg.exe", "ffprobe.exe"):
        if not (dest / need).exists():
            raise SystemExit(f"{need} missing from the FFmpeg archive")
    return dest


def build_models(work: Path, llm: str, llama_tag: str, cuda_llama: bool) -> Path:
    models = work / "models"
    shutil.rmtree(models, ignore_errors=True)
    models.mkdir(parents=True)
    shutil.copy2(ROOT / "models" / "manifest.json", models / "manifest.json")   # fetch_assets and the installed app both read it from here
    cmd = [sys.executable, ROOT / "packaging" / "fetch_assets.py", "--models-dir", models, "--target", "win", "--parts", "llama,llm,whisper", "--llm", llm]
    if llama_tag:
        cmd += ["--llama-tag", llama_tag]
    if not cuda_llama:
        cmd.append("--no-cuda")
    run(cmd)
    return models


def build_electron(work: Path, version: str) -> Path:
    d = ROOT / "desktop"
    run(["npm", "ci"], cwd=d, shell=True)
    pkg = json.loads((d / "package.json").read_text())
    if pkg["version"] != version:
        raise SystemExit(f"desktop/package.json is {pkg['version']} but the build is {version}")
    out = work / "electron"
    shutil.rmtree(out, ignore_errors=True)
    run(["npx", "--no-install", "electron-packager", ".", "ClipFactory", "--platform=win32", "--arch=x64", f"--out={out}", "--overwrite",
         "--prune=true", f"--icon={d / 'assets' / 'icon.ico'}", f"--app-version={version}", "--executable-name=ClipFactory",
         "--ignore=^/test", "--ignore=^/build", "--win32metadata.CompanyName=Clip Factory", "--win32metadata.ProductName=Clip Factory",
         "--win32metadata.FileDescription=Clip Factory", "--win32metadata.OriginalFilename=ClipFactory.exe"], cwd=d, shell=True)
    app = out / "ClipFactory-win32-x64"
    if not (app / "ClipFactory.exe").exists():
        raise SystemExit("electron-packager did not produce ClipFactory.exe")
    return app


def compile_inno(name: str, stage: Path, out: Path, version: str, models: Path | None) -> None:
    iscc = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    cmd = [iscc, f"/DAppVersion={version}", f"/DStageDir={stage}", f"/DOutDir={out}", "/Qp"]
    if models is None:
        cmd.append("/DAppOnly=1")
    else:
        cmd.append(f"/DModelsDir={models}")
    cmd.append(str(ROOT / "packaging" / "inno" / "clipfactory.iss"))
    log("compiling", name)
    run(cmd)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--version", default=json.loads((ROOT / "desktop" / "package.json").read_text())["version"])
    ap.add_argument("--llm", default=None, help="model id from models/manifest.json (default: the manifest default)")
    ap.add_argument("--llama-tag", default="")
    ap.add_argument("--no-cuda-whisper", action="store_true")
    ap.add_argument("--no-cuda-llama", action="store_true")
    ap.add_argument("--update-base-url", default="", help="where ClipFactory-Update-X.exe will be published (goes into latest.json)")
    ap.add_argument("--skip-full", action="store_true", help="only build the app-only update installer")
    a = ap.parse_args()

    manifest = json.loads((ROOT / "models" / "manifest.json").read_text())
    llm = a.llm or manifest["llm"]["default"]
    a.work.mkdir(parents=True, exist_ok=True)
    a.out.mkdir(parents=True, exist_ok=True)
    stage = a.work / "stage"
    shutil.rmtree(stage, ignore_errors=True)

    build_ui(a.work)
    build_backend(a.work)
    build_python(a.work, cuda_whisper=not a.no_cuda_whisper)
    build_ffmpeg(a.work)
    models = None if a.skip_full else build_models(a.work, llm, a.llama_tag, cuda_llama=not a.no_cuda_llama)
    app = build_electron(a.work, a.version)
    for sub in ("python", "backend", "ffmpeg", "ui"):
        shutil.copytree(stage / sub, app / sub, dirs_exist_ok=True)
    shutil.copy2(ROOT / "README.md", app / "README.txt")
    write_notices(app / "THIRD_PARTY_NOTICES.txt", {**manifest, "llm": {**manifest["llm"], "default": llm}}, extra_cuda=not a.no_cuda_whisper)

    compile_inno("update installer", app, a.out, a.version, None)
    update_exe = a.out / f"ClipFactory-Update-{a.version}.exe"
    (a.out / "latest.json").write_text(json.dumps(latest_json(a.version, update_exe, a.update_base_url), indent=2))
    if models is not None:
        compile_inno("full installer", app, a.out, a.version, models)

    sums = []
    info = {"version": a.version, "llm": llm, "files": {}}
    for f in sorted(a.out.iterdir()):
        if f.is_file() and f.suffix.lower() in (".exe", ".bin"):
            h = sha256(f)
            sums.append(f"{h}  {f.name}")
            info["files"][f.name] = {"sha256": h, "bytes": f.stat().st_size}
    (a.out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n")
    (a.out / "build-manifest.json").write_text(json.dumps(info, indent=2))
    log("done:", ", ".join(info["files"]))


if __name__ == "__main__":
    main()
