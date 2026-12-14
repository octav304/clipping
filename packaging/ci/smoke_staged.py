#!/usr/bin/env python3
"""Fast feedback (minutes, not hours): launch the freshly packaged app folder (before it is wrapped into the installer) with a clean environment
and report what it did. Prints desktop.log and the backend output, which is exactly what is needed to debug a startup problem.
Usage: python smoke_staged.py <staged-app-dir> <models-dir-with-manifest>"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    app, models = Path(sys.argv[1]), Path(sys.argv[2])
    data = Path(os.environ.get("RUNNER_TEMP", ".")) / "smoke-data"
    shutil.copytree(models, app / "models", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.gguf", "*.bin", "llama", "whisper", "llm"))  # manifest only: checks wiring, not inference
    sr = os.environ["SystemRoot"]
    env = {k: os.environ[k] for k in ("SystemRoot", "windir", "ComSpec", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "ProgramData", "PATHEXT") if k in os.environ}
    env["PATH"] = rf"{sr}\System32;{sr}"
    env["CLIPFACTORY_DESKTOP_DATA"] = str(data)
    p = subprocess.Popen([str(app / "ClipFactory.exe")], env=env, cwd=str(app))
    log = data / "logs" / "desktop.log"
    ok = err = False
    t0 = time.time()
    while time.time() - t0 < 180 and not (ok or err):
        time.sleep(2)
        if log.exists():
            text = log.read_text(errors="ignore")
            ok, err = "status: Opening your workspace" in text, "ERROR:" in text
        if p.poll() is not None:
            break
    time.sleep(3)
    print("---- desktop.log ----")
    print(log.read_text(errors="ignore")[-6000:] if log.exists() else "(no desktop.log was written)")
    for extra in (data / "logs" / "clipfactory.log",):
        if extra.exists():
            print(f"---- {extra.name} (tail) ----")
            print(extra.read_text(errors="ignore")[-3000:])
    print("exit code of app:", p.poll())
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    if ok and not err:
        print("SMOKE OK: the packaged app started its engine and opened the workspace")
        return 0
    print("SMOKE FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
