import threading
import time

import pytest

from app.db import SessionLocal
from app.jobs.queue import Cancelled, JobQueue
from app.models import Job


def wait_for(job_id, states, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        with SessionLocal() as db:
            j = db.get(Job, job_id)
            if j.status in states:
                return j
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} never reached {states}")


@pytest.fixture()
def queue():
    q = JobQueue()
    q.start()
    yield q
    q.stop()


def enqueue(q, t, **kw):
    with SessionLocal() as db:
        return q.enqueue(db, t, {}, label=t, **kw).id


def test_job_runs_and_reports_result(queue):
    queue.register("ingest", lambda ctx: (ctx.progress(0.5, "half"), {"ok": True})[1])
    j = wait_for(enqueue(queue, "ingest"), {"succeeded", "failed"})
    assert j.status == "succeeded" and j.result == {"ok": True} and j.progress == 1.0 and j.attempts == 1


def test_failure_is_recorded_with_error_and_hook_called(queue):
    seen = []
    queue.register("ingest", lambda ctx: 1 / 0, lambda db, job, err: seen.append(err))
    j = wait_for(enqueue(queue, "ingest"), {"failed", "succeeded"})
    assert j.status == "failed" and "ZeroDivisionError" in j.error and seen


def test_cancel_running_job_and_retry(queue):
    started, release = threading.Event(), threading.Event()

    def slow(ctx):
        started.set()
        while not release.is_set():
            ctx.check_cancel()
            time.sleep(0.02)
        return {"done": True}

    queue.register("ingest", slow)
    jid = enqueue(queue, "ingest")
    assert started.wait(5)
    assert queue.cancel(jid) is True
    assert wait_for(jid, {"cancelled"}).status == "cancelled"
    assert queue.cancel(jid) is False            # already finished
    release.set()
    assert queue.retry(jid) is True
    assert wait_for(jid, {"succeeded"}).attempts == 2


def test_cancel_queued_job_never_starts(queue):
    queue.register("ingest", lambda ctx: {})
    queue.stop()                                  # nothing dispatches
    jid = enqueue(queue, "ingest")
    assert queue.cancel(jid) is True
    with SessionLocal() as db:
        assert db.get(Job, jid).status == "cancelled"


def test_dependency_waits_and_failed_dependency_fails_dependant(queue):
    order = []
    queue.register("ingest", lambda ctx: order.append("a") or {})
    queue.register("proxy", lambda ctx: order.append("b") or {})
    a = enqueue(queue, "ingest")
    b = enqueue(queue, "proxy", depends_on=a)
    wait_for(b, {"succeeded"})
    assert order == ["a", "b"]

    queue.register("transcribe", lambda ctx: (_ for _ in ()).throw(RuntimeError("boom")))
    queue.register("analyze", lambda ctx: {})
    t = enqueue(queue, "transcribe")
    an = enqueue(queue, "analyze", depends_on=t)
    j = wait_for(an, {"failed", "succeeded"})
    assert j.status == "failed" and "Dependency" in j.error


def test_recover_requeues_interrupted_jobs():
    q = JobQueue()
    with SessionLocal() as db:
        j = Job(type="ingest", status="running", payload={}, attempts=1)
        db.add(j); db.commit(); jid = j.id
    q.recover()
    with SessionLocal() as db:
        j = db.get(Job, jid)
        assert j.status == "queued" and "resumed" in j.log.lower()


def test_unknown_job_type_fails_cleanly(queue):
    j = wait_for(enqueue(queue, "no_such_type"), {"failed", "succeeded"})
    assert j.status == "failed" and "No handler" in j.error


def test_concurrency_limit_is_respected(queue):
    running, peak, lock = 0, 0, threading.Lock()

    def work(ctx):
        nonlocal running, peak
        with lock:
            running += 1; peak = max(peak, running)
        time.sleep(0.25)
        with lock:
            running -= 1
        return {}

    queue.register("render_clip", work)
    ids = [enqueue(queue, "render_clip") for _ in range(5)]
    for i in ids:
        wait_for(i, {"succeeded"}, timeout=20)
    assert 1 <= peak <= queue.limits["render"]
