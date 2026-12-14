"""Windows: never let a child process open a console window.

The desktop app starts the backend without a console. A console program (ffmpeg, ffprobe, yt-dlp, nvidia-smi) started from such a process gets
a NEW visible console window unless CREATE_NO_WINDOW is passed — a black box flashing for every render. Instead of remembering the flag at
every call site, it is added here to every subprocess.Popen the backend makes. No effect on other platforms."""
from __future__ import annotations

import os
import subprocess

CREATE_NO_WINDOW = 0x08000000


def install(popen=subprocess.Popen, is_windows: bool | None = None) -> bool:
    """Patch `popen` (a class) so new processes get CREATE_NO_WINDOW. Returns True when it patched."""
    if is_windows is None:
        is_windows = os.name == "nt"
    if not is_windows or getattr(popen, "_cf_no_window", False):
        return False
    original = popen.__init__

    def __init__(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | CREATE_NO_WINDOW
        original(self, *args, **kwargs)

    popen.__init__ = __init__
    popen._cf_no_window = True
    return True
