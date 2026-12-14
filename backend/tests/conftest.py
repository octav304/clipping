"""Test setup: every test run gets its own empty data dir, set BEFORE the app modules are imported
(settings are read once at import time)."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="clipfactory-tests-")
os.environ["CLIPFACTORY_DATA_DIR"] = _tmp
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("OPENAI_API_KEY", None)
os.environ["CLIPFACTORY_LLM_PROVIDER"] = "auto"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    from app.db import init_db
    init_db()
    yield


def words(text: str, start: float = 0.0, wps: float = 2.5, gap_after: dict[int, float] | None = None):
    """Build word-timed tokens from text. gap_after[i] adds a pause after word i."""
    out, t, d = [], start, 1.0 / wps
    for i, w in enumerate(text.split()):
        out.append({"w": w, "s": round(t, 3), "e": round(t + d * 0.9, 3)})
        t += d + (gap_after or {}).get(i, 0.0)
    return out
