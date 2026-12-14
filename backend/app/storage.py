"""Storage abstraction. Local disk now; implement `Storage` for S3/GCS later.

All DB rows reference files by *key* (relative POSIX path), never by absolute path.
FFmpeg needs real paths, so `local_path()` is part of the interface (a cloud implementation
would download to a cache and return that path).
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import BinaryIO, Protocol

from .config import get_settings


class Storage(Protocol):
    def local_path(self, key: str) -> Path: ...
    def new_path(self, key: str) -> Path: ...  # path to write to (parents created)
    def exists(self, key: str) -> bool: ...
    def size(self, key: str) -> int: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def save_stream(self, key: str, stream: BinaryIO) -> int: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents and p != self.root:
            raise ValueError(f"storage key escapes root: {key!r}")
        return p

    def local_path(self, key: str) -> Path:
        return self._safe(key)

    def new_path(self, key: str) -> Path:
        p = self._safe(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def exists(self, key: str) -> bool:
        return self._safe(key).exists()

    def size(self, key: str) -> int:
        return self._safe(key).stat().st_size

    def delete(self, key: str) -> None:
        p = self._safe(key)
        if p.is_file():
            p.unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        p = self._safe(prefix)
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file():
            p.unlink(missing_ok=True)

    def save_stream(self, key: str, stream: BinaryIO) -> int:
        p = self.new_path(key)
        tmp = p.with_suffix(p.suffix + ".part")
        total = 0
        with open(tmp, "wb") as out:
            while chunk := stream.read(1024 * 1024):
                out.write(chunk)
                total += len(chunk)
        tmp.replace(p)
        return total


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(get_settings().storage_dir)
    return _storage
