#!/usr/bin/env python3
"""Clip Factory launcher (Windows / macOS / Linux).

    python start.py                 # set up (first run only) and start on http://127.0.0.1:8000
    python start.py --port 9000     # another port
    python start.py --no-browser    # don't open a browser tab
    python start.py --reinstall     # force re-installing Python dependencies
    python start.py --check         # only check the environment, then exit

Only the Python standard library is used here, so this runs before anything is installed.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
VENV = ROOT / ".venv"
REQ = BACKEND / "requirements.txt"
STAMP = VENV / ".requirements.sha256"
MIN_PY = (3, 10)


def say(msg: str) -> None:
    print(f"[clip-factory] {msg}", flush=True)


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def load_env_value(name: str, default: str) -> str:
    """Read CLIPFACTORY_* from the process env or the .env file (without extra dependencies)."""
    if os.environ.get(name):
        return os.environ[name]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if k.strip() == name and v.strip():
                    return v.strip().strip('"').strip("'")
    return default


def check_environment() -> bool:
    ok = True
    if sys.version_info < MIN_PY:
        say(f"Python {MIN_PY[0]}.{MIN_PY[1]}+ is required (you have {sys.version.split()[0]}).")
        ok = False
    for tool in ("ffmpeg", "ffprobe"):
        path = load_env_value("CLIPFACTORY_" + tool.upper() + "_BIN", tool)
        if shutil.which(path) is None:
            say(f"'{tool}' was not found. Install FFmpeg (https://ffmpeg.org/download.html) and make sure it is on your PATH.")
            say("   macOS: brew install ffmpeg   |   Ubuntu/Debian: sudo apt install ffmpeg   |   Windows: winget install Gyan.FFmpeg")
            ok = False
    if not (BACKEND / "static" / "index.html").exists():
        say("The web UI build (backend/static) is missing. Run:  cd frontend && npm install && npm run build  "
            "then copy frontend/out to backend/static. See README.md.")
        ok = False
    return ok


def ensure_venv(force: bool) -> None:
    if not venv_python().exists():
        say("Creating virtual environment (.venv) …")
        venv.EnvBuilder(with_pip=True, clear=False).create(VENV)
    digest = hashlib.sha256(REQ.read_bytes()).hexdigest()
    if not force and STAMP.exists() and STAMP.read_text().strip() == digest:
        return
    say("Installing Python dependencies (first run takes a few minutes) …")
    subprocess.check_call([str(venv_python()), "-m", "pip", "install", "--upgrade", "pip", "-q"])
    subprocess.check_call([str(venv_python()), "-m", "pip", "install", "-r", str(REQ)])
    STAMP.write_text(digest)


def open_when_ready(url: str, health: str, timeout: float = 90) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(health, timeout=2) as r:
                if r.status == 200:
                    say(f"Ready → {url}")
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.5)


def main() -> int:
    ap = argparse.ArgumentParser(description="Clip Factory launcher")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--reinstall", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    if not check_environment():
        return 1
    if a.check:
        say("Environment OK.")
        return 0
    ensure_venv(a.reinstall)

    host = a.host or load_env_value("CLIPFACTORY_HOST", "127.0.0.1")
    port = a.port or int(load_env_value("CLIPFACTORY_PORT", "8000"))
    env = {**os.environ, "CLIPFACTORY_HOST": host, "CLIPFACTORY_PORT": str(port), "PYTHONUNBUFFERED": "1"}
    shown = "localhost" if host in ("0.0.0.0", "127.0.0.1") else host
    url = f"http://{shown}:{port}"
    if not a.no_browser:
        threading.Thread(target=open_when_ready, args=(url, f"{url}/api/health"), daemon=True).start()
    say(f"Starting on {url}   (Ctrl+C to stop; queued jobs resume next time)")
    try:
        return subprocess.call([str(venv_python()), "-m", "app.main"], cwd=BACKEND, env=env)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
