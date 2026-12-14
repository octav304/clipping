"""Persistent job queue: jobs live in the DB, workers are threads in the API process.

* Resume: on startup, jobs left in `running` go back to `queued`.
* Cancel: sets a flag, kills registered subprocesses (FFmpeg), job ends as `cancelled`.
* Retry: failed/cancelled jobs can be re-queued.
* Concurrency: per-pool limits (render / transcribe / analyze / io) from settings.
* Dependencies: a job can wait for another (e.g. analyze waits for transcribe).
* Progress: only ever reported by the handler from real work (FFmpeg out_time, segments done, ...).
"""
from __future__ import annotations

import logging
import subprocess
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import select, update

from ..config import get_settings
from ..db import SessionLocal
from ..models import Job

log = logging.getLogger("clipfactory.jobs")

POOL_OF_TYPE = {
    "render_clip": "render",
    "transcribe": "transcribe",
    "analyze": "analyze",
    "ingest": "io",
    "proxy": "io",
    "import_url": "io",
    "export": "io",
}


class Cancelled(Exception):
    pass


class JobContext:
    """Passed to handlers. Everything a handler needs to report progress / honour cancellation."""

    def __init__(self, queue: "JobQueue", job_id: int, payload: dict[str, Any]):
        self.queue = queue
        self.job_id = job_id
        self.payload = payload
        self._procs: list[subprocess.Popen] = []
        self._last_flush = 0.0
        self._log_lines: list[str] = []
        self._last_progress = 0.0
        self._last_message = ""

    # -- progress / logging -------------------------------------------------
    def progress(self, frac: float, message: str | None = None, force: bool = False) -> None:
        frac = max(0.0, min(1.0, float(frac)))
        self._last_progress = frac
        if message is not None:
            self._last_message = message
        now = time.monotonic()
        if force or now - self._last_flush >= 0.7:
            self._last_flush = now
            self.queue._set(self.job_id, progress=frac, message=self._last_message[:500])
        self.check_cancel()

    def log(self, line: str) -> None:
        stamp = datetime.utcnow().strftime("%H:%M:%S")
        self._log_lines.append(f"[{stamp}] {line}")
        self.flush_log()

    def flush_log(self) -> None:
        if not self._log_lines:
            return
        lines, self._log_lines = self._log_lines, []
        with SessionLocal() as db:
            job = db.get(Job, self.job_id)
            if job:
                text = (job.log or "") + "\n".join(lines) + "\n"
                job.log = text[-60000:]
                db.commit()

    # -- cancellation -------------------------------------------------------
    def is_cancelled(self) -> bool:
        return self.job_id in self.queue._cancel_flags

    def check_cancel(self) -> None:
        if self.is_cancelled():
            raise Cancelled()

    def register_process(self, proc: subprocess.Popen) -> None:
        self._procs.append(proc)
        if self.is_cancelled():
            _kill(proc)

    def unregister_process(self, proc: subprocess.Popen) -> None:
        if proc in self._procs:
            self._procs.remove(proc)


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:  # pragma: no cover
        pass


Handler = Callable[[JobContext], dict | None]
FailHook = Callable[[Any, Job, str], None]  # (db, job, error_message)


class JobQueue:
    def __init__(self) -> None:
        s = get_settings()
        self.limits = {
            "render": s.render_concurrency,
            "transcribe": s.transcribe_concurrency,
            "analyze": s.analyze_concurrency,
            "io": s.io_concurrency,
        }
        self.handlers: dict[str, Handler] = {}
        self.fail_hooks: dict[str, FailHook] = {}
        self._running: dict[int, str] = {}  # job_id -> pool
        self._contexts: dict[int, JobContext] = {}
        self._cancel_flags: set[int] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._executors = {p: ThreadPoolExecutor(max_workers=n, thread_name_prefix=f"job-{p}") for p, n in self.limits.items()}

    # ------------------------------------------------------------------ API
    def register(self, job_type: str, handler: Handler, on_fail: FailHook | None = None) -> None:
        self.handlers[job_type] = handler
        if on_fail:
            self.fail_hooks[job_type] = on_fail

    def enqueue(self, db, job_type: str, payload: dict | None = None, *, campaign_id: int | None = None,
                ref_type: str | None = None, ref_id: int | None = None, label: str = "",
                depends_on: int | None = None, priority: int = 0) -> Job:
        job = Job(type=job_type, payload=payload or {}, campaign_id=campaign_id, ref_type=ref_type, ref_id=ref_id,
                  label=label, depends_on=depends_on, priority=priority)
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    def cancel(self, job_id: int) -> bool:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if not job or job.status in ("succeeded", "failed", "cancelled"):
                return False
            if job.status == "queued":
                job.status = "cancelled"
                job.finished_at = datetime.utcnow()
                job.message = "Cancelled before start"
                db.commit()
                self._run_fail_hook(db, job, "cancelled")
                return True
            job.cancel_requested = True
            db.commit()
        self._cancel_flags.add(job_id)
        ctx = self._contexts.get(job_id)
        if ctx:
            for p in list(ctx._procs):
                _kill(p)
        return True

    def retry(self, job_id: int) -> bool:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if not job or job.status not in ("failed", "cancelled"):
                return False
            job.status = "queued"
            job.error = None
            job.progress = 0.0
            job.message = "Re-queued"
            job.cancel_requested = False
            job.started_at = None
            job.finished_at = None
            db.commit()
        self._cancel_flags.discard(job_id)
        return True

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.recover()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="job-dispatcher", daemon=True)
        self._thread.start()
        log.info("job queue started: %s", self.limits)

    def stop(self) -> None:
        self._stop.set()
        for jid, ctx in list(self._contexts.items()):
            for p in list(ctx._procs):
                _kill(p)
        for ex in self._executors.values():
            ex.shutdown(wait=False, cancel_futures=True)

    def recover(self) -> None:
        """Jobs that were running when the app died are put back in the queue."""
        with SessionLocal() as db:
            rows = db.execute(select(Job).where(Job.status == "running")).scalars().all()
            for j in rows:
                j.status = "queued"
                j.message = "Resumed after restart"
                j.progress = 0.0
                j.log = (j.log or "") + "[resumed after application restart]\n"
            db.commit()
            if rows:
                log.info("re-queued %d interrupted job(s)", len(rows))

    # -------------------------------------------------------------- internals
    def _set(self, job_id: int, **fields: Any) -> None:
        with SessionLocal() as db:
            db.execute(update(Job).where(Job.id == job_id).values(**fields))
            db.commit()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._dispatch_once()
            except Exception:  # pragma: no cover
                log.exception("dispatcher error")
            self._stop.wait(0.4)

    def _dispatch_once(self) -> None:
        with SessionLocal() as db:
            with self._lock:
                counts: dict[str, int] = {}
                for pool in self._running.values():
                    counts[pool] = counts.get(pool, 0) + 1
                if all(counts.get(p, 0) >= n for p, n in self.limits.items()):
                    return
            queued = db.execute(select(Job).where(Job.status == "queued").order_by(Job.priority.desc(), Job.id.asc()).limit(200)).scalars().all()
            for job in queued:
                if job.id in self._running:
                    continue
                pool = POOL_OF_TYPE.get(job.type, "io")
                if counts.get(pool, 0) >= self.limits[pool]:
                    continue
                if job.depends_on:
                    dep = db.get(Job, job.depends_on)
                    if dep and dep.status in ("failed", "cancelled"):
                        job.status = "failed"
                        job.error = f"Dependency job #{dep.id} ({dep.type}) {dep.status}: {dep.error or ''}".strip()
                        job.finished_at = datetime.utcnow()
                        db.commit()
                        self._run_fail_hook(db, job, job.error)
                        continue
                    if dep and dep.status != "succeeded":
                        continue
                job.status = "running"
                job.started_at = datetime.utcnow()
                job.attempts += 1
                job.progress = 0.0
                job.message = "Starting"
                db.commit()
                counts[pool] = counts.get(pool, 0) + 1
                with self._lock:
                    self._running[job.id] = pool
                self._executors[pool].submit(self._run, job.id, job.type, dict(job.payload or {}))

    def _run(self, job_id: int, job_type: str, payload: dict) -> None:
        ctx = JobContext(self, job_id, payload)
        self._contexts[job_id] = ctx
        status, error, result = "succeeded", None, {}
        try:
            handler = self.handlers.get(job_type)
            if not handler:
                raise RuntimeError(f"No handler registered for job type '{job_type}'")
            result = handler(ctx) or {}
        except Cancelled:
            status, error = "cancelled", None
        except Exception as e:  # noqa: BLE001
            status, error = "failed", f"{type(e).__name__}: {e}"
            log.error("job %s (%s) failed: %s\n%s", job_id, job_type, e, traceback.format_exc())
            ctx._log_lines.append("ERROR " + traceback.format_exc()[-3000:])
        finally:
            ctx.flush_log()
            self._contexts.pop(job_id, None)
            self._cancel_flags.discard(job_id)
            with self._lock:
                self._running.pop(job_id, None)
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if not job:
                return
            job.status = status
            job.error = error
            job.result = result if isinstance(result, dict) else {}
            job.finished_at = datetime.utcnow()
            if status == "succeeded":
                job.progress = 1.0
                job.message = job.message if job.message and job.message != "Starting" else "Done"
            elif status == "cancelled":
                job.message = "Cancelled"
            db.commit()
            if status in ("failed", "cancelled"):
                self._run_fail_hook(db, job, error or "cancelled")

    def _run_fail_hook(self, db, job: Job, error: str) -> None:
        hook = self.fail_hooks.get(job.type)
        if hook:
            try:
                hook(db, job, error)
                db.commit()
            except Exception:  # pragma: no cover
                log.exception("fail hook error")


queue = JobQueue()
