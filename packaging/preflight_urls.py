#!/usr/bin/env python3
"""Fails fast (in seconds, before a multi-hour build) if any download the installer build depends on has moved or disappeared.
Needs network access; run by the build workflow. Environment: GITHUB_TOKEN (optional), LLM_ID (optional model override)."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_windows as bw  # noqa: E402
import fetch_assets as fa  # noqa: E402

ROOT = HERE.parent
problems: list[str] = []


def head(url: str, what: str) -> None:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "clipfactory-build"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print(f"ok   {what}: HTTP {r.status}")
    except urllib.error.HTTPError as e:
        problems.append(f"{what}: HTTP {e.code} for {url}")
    except Exception as e:  # noqa: BLE001
        problems.append(f"{what}: {e!r} for {url}")


def main() -> int:
    m = json.loads((ROOT / "models" / "manifest.json").read_text())
    llm_id = os.environ.get("LLM_ID") or m["llm"]["default"]
    if llm_id not in m["llm"]["entries"]:
        problems.append(f"unknown model id {llm_id!r}")
    else:
        e = m["llm"]["entries"][llm_id]
        print(f"model: {llm_id} ({e.get('license')})")
        if "NON-COMMERCIAL" in e.get("license", "").upper() and not os.environ.get("ALLOW_NONCOMMERCIAL_MODELS"):
            problems.append(f"{llm_id} has a non-commercial licence; refusing to build a release with it (set the workflow input only for tests)")
        head(f"https://huggingface.co/{e['repo']}/resolve/main/{e['file']}", f"language model file {e['file']}")
    from faster_whisper.utils import _MODELS  # the exact repo faster-whisper will download from
    wid = m["whisper"]["default"]
    head(f"https://huggingface.co/{_MODELS[wid]}/resolve/main/model.bin", f"Whisper weights {_MODELS[wid]}")
    head(bw.PY_EMBED_URL, "embeddable Python")
    # llama.cpp release must contain a Windows CPU build, a CUDA build and the CUDA runtime
    tag = m["llama_cpp"].get("tag", "latest")
    rel = fa._gh("https://api.github.com/repos/ggml-org/llama.cpp/releases/" + ("latest" if tag == "latest" else f"tags/{tag}"))
    names = [a["name"] for a in rel["assets"]]
    for kind in ("cpu", "cuda", "cudart"):
        try:
            print(f"ok   llama.cpp {rel['tag_name']} {kind}: {fa.pick_asset(names, 'win', kind)}")
        except fa.FetchError as ex:
            problems.append(str(ex))
    req = urllib.request.Request(bw.FFMPEG_RELEASE_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "clipfactory-build",
                                                                 **({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print("ok   ffmpeg:", bw.pick_ffmpeg_asset(json.load(r)["assets"])["name"])
    except (SystemExit, Exception) as ex:  # noqa: BLE001
        problems.append(f"ffmpeg build: {ex}")
    if problems:
        print("\nPRE-FLIGHT FAILED:\n - " + "\n - ".join(problems))
        return 1
    print("\nall downloads exist")
    return 0


if __name__ == "__main__":
    sys.exit(main())
