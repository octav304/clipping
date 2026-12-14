"""Backend features the desktop shell relies on: per-launch token, graceful shutdown, diagnostics, log file."""
from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import main as appmain
from app.config import get_settings

S = get_settings()


@pytest.fixture()
def client():
    return TestClient(appmain.app)


def test_without_a_token_configured_everything_is_open(client, monkeypatch):
    monkeypatch.setattr(S, "api_token", None)
    assert client.get("/api/campaigns").status_code == 200


def test_token_gate_blocks_other_programs_but_not_the_window(client, monkeypatch):
    monkeypatch.setattr(S, "api_token", "s3cret-token")
    assert client.get("/api/health").status_code == 200                       # the launcher must be able to see the server is up
    r = client.get("/api/campaigns")
    assert r.status_code == 401 and "Not authorised" in r.json()["detail"]
    assert client.get("/api/campaigns", headers={"X-ClipFactory-Token": "wrong"}).status_code == 401
    assert client.get("/api/campaigns", headers={"X-ClipFactory-Token": "s3cret-token"}).status_code == 200
    client.cookies.set("cf_token", "s3cret-token")
    assert client.get("/api/campaigns").status_code == 200                    # the window carries it as a cookie (also for <video> tags)
    client.cookies.clear()
    assert client.get("/").status_code == 401                                 # the UI files too
    assert client.post("/api/system/shutdown").status_code == 401


def test_shutdown_needs_the_launcher(client, monkeypatch):
    monkeypatch.setattr(appmain, "_server", None)
    assert client.post("/api/system/shutdown").status_code == 409

    class FakeServer:
        should_exit = False
    fake = FakeServer()
    monkeypatch.setattr(appmain, "_server", fake)
    assert client.post("/api/system/shutdown").json() == {"ok": True} and fake.should_exit is True


def test_diagnostics_zip_has_no_secrets(client, monkeypatch):
    monkeypatch.setattr(S, "api_token", None)
    monkeypatch.setattr(S, "anthropic_api_key", "sk-ant-SECRET-VALUE")
    (S.data_dir / "logs").mkdir(parents=True, exist_ok=True)
    (S.data_dir / "logs" / "clipfactory.log").write_text("a log line\n")
    r = client.get("/api/system/diagnostics")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "system.json" in names and "logs/clipfactory.log" in names
    blob = b"".join(z.read(n) for n in names)
    assert b"SECRET-VALUE" not in blob
    info = json.loads(z.read("system.json"))
    assert info["app_version"] == S.app_version and "ai" in info and "jobs" in info


def test_system_status_includes_ai_and_version(client, monkeypatch):
    monkeypatch.setattr(S, "api_token", None)
    d = client.get("/api/system").json()
    assert d["version"] == S.app_version and "models" in d["ai"] and "hardware" in d["ai"] and "local" in d["llm"]


def test_selftest_reports_missing_engine_clearly(client, monkeypatch, tmp_path):
    monkeypatch.setattr(S, "api_token", None)
    monkeypatch.setattr(S, "models_dir", tmp_path)
    r = client.post("/api/system/ai/selftest").json()
    assert r["ok"] is False and "language model" in r["error"].lower() or "engine" in r["error"].lower()


def test_logging_goes_to_a_file(client):
    import logging
    appmain.setup_logging()
    logging.getLogger("clipfactory").info("hello-log-file")
    for h in logging.getLogger().handlers:
        h.flush()
    assert "hello-log-file" in (S.data_dir / "logs" / "clipfactory.log").read_text(encoding="utf-8")
