"""Clip Factory API + static UI. Start with:  python -m app.main  (or ./start.sh)"""
from __future__ import annotations

import hmac
import logging
import shutil
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from .config import get_settings
from .db import SessionLocal, init_db
from .jobs import handlers_ai, handlers_media, handlers_render
from .jobs.queue import queue
from .models import Preset
from .routers import ai, assets, campaigns, clips, exports, misc, storage_admin, videos
from .services import media
from .services.render.presets import BUILTIN_PRESETS

S = get_settings()
from . import winproc  # noqa: E402

winproc.install()


def setup_logging() -> None:
    """Always log to <data>/logs/clipfactory.log (rotating) so problems can be diagnosed after the fact; console only if there is one."""
    from logging.handlers import RotatingFileHandler

    handlers: list[logging.Handler] = []
    try:
        (S.data_dir / "logs").mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(S.data_dir / "logs" / "clipfactory.log", maxBytes=5_000_000, backupCount=4, encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers, force=True)


setup_logging()
log = logging.getLogger("clipfactory")
_server = None  # the uvicorn.Server when started through main(); lets /api/system/shutdown stop it cleanly


def seed_presets() -> None:
    with SessionLocal() as db:
        for p in BUILTIN_PRESETS:
            row = db.scalar(select(Preset).where(Preset.key == p["key"]))
            if row is None:
                db.add(Preset(key=p["key"], name=p["name"], description=p["description"], settings=p["settings"], builtin=True))
            else:  # keep built-ins in sync with the code
                row.name, row.description, row.settings = p["name"], p["description"], p["settings"]
        db.commit()


def cleanup_tmp() -> None:
    """Temp dirs of jobs that died with the previous process."""
    for d in S.tmp_dir.glob("*"):
        shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink(missing_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_presets()
    cleanup_tmp()
    handlers_media.register()
    handlers_ai.register()
    handlers_render.register()
    queue.start()
    if S.offline:
        import os
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    st = media.ffmpeg_available()
    if not all(st.values()):
        log.error("FFmpeg/ffprobe not found on PATH — importing and rendering will fail until it is installed.")
    yield
    queue.stop()
    from .services.analysis import local_llm
    local_llm.shutdown()


app = FastAPI(title="Clip Factory", version=S.app_version, lifespan=lifespan)


class TokenGate:
    """Desktop build: only the app window (which holds the per-launch token) may talk to the local server. Defence in depth —
    the server also listens on 127.0.0.1 only. /api/health stays open so the launcher can see that the server is up."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and S.api_token and scope.get("path") != "/api/health":
            hdrs = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            cookie = next((c.split("=", 1)[1] for c in hdrs.get("cookie", "").split("; ") if c.startswith("cf_token=")), "")
            given = hdrs.get("x-clipfactory-token", "") or cookie
            if not hmac.compare_digest(given.encode(), S.api_token.encode()):
                if scope["type"] == "http":
                    body = b'{"detail":"Not authorised: this server only talks to the Clip Factory window."}'
                    await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"application/json"),
                                                                                         (b"content-length", str(len(body)).encode())]})
                    await send({"type": "http.response.body", "body": body})
                return
        await self.inner(scope, receive, send)


app.add_middleware(TokenGate)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in S.cors_origins.split(",") if o.strip()],
                   allow_methods=["*"], allow_headers=["*"])
for r in (campaigns.router, videos.router, ai.router, clips.router, exports.router, misc.router, assets.router, storage_admin.router):
    app.include_router(r)


@app.post("/api/system/shutdown")
def shutdown():
    """Graceful stop used by the desktop launcher: finishes the request, stops the job queue (running jobs resume next start) and exits."""
    if _server is None:
        return JSONResponse({"detail": "Not started through the launcher; stop the process instead."}, status_code=409)
    _server.should_exit = True
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True, **media.ffmpeg_available()}


@app.exception_handler(Exception)
async def unhandled(_, exc: Exception):  # readable errors instead of an opaque 500 page
    log.exception("unhandled error")
    return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)


# ---- static UI (Next.js export) -------------------------------------------------
if S.static_dir.exists():
    class SPA(StaticFiles):
        async def get_response(self, path, scope):
            try:
                return await super().get_response(path, scope)
            except Exception:
                idx = Path(S.static_dir) / "404.html"
                return FileResponse(idx, status_code=404) if idx.exists() else JSONResponse({"detail": "Not found"}, status_code=404)

    app.mount("/", SPA(directory=S.static_dir, html=True), name="ui")
else:
    @app.get("/")
    def no_ui():
        return {"message": "API is running. The UI has not been built yet (see README).", "docs": "/docs"}


def main() -> None:
    global _server
    import uvicorn

    _server = uvicorn.Server(uvicorn.Config(app, host=S.host, port=S.port, log_level="info", log_config=None))
    _server.run()


if __name__ == "__main__":
    main()
