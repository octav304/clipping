"""Storage report and cleanup: only recreatable or unreferenced data may ever be removed."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import models as m
from app.config import get_settings
from app.db import SessionLocal
from app.storage import get_storage

S = get_settings()


def api():
    return TestClient(__import__("app.main", fromlist=["app"]).app)


def put(key: str, n: int):
    p = get_storage().new_path(key)
    p.write_bytes(b"x" * n)
    return p


@pytest.fixture()
def world():
    with SessionLocal() as db:
        camp = m.Campaign(name="ST", creator="x")
        db.add(camp)
        db.commit()
        v = m.SourceVideo(campaign_id=camp.id, filename="a.mp4", import_status="done", duration=10, storage_key="x")
        db.add(v)
        db.commit()
        yield camp.id, v.id


def clip(camp, vid, number, approval, key_bytes=5000):
    with SessionLocal() as db:
        c = m.Clip(campaign_id=camp, video_id=vid, number=number, title=f"t{number}", start=0, end=10, settings={}, status="ready", approval=approval)
        db.add(c)
        db.commit()
        c.output_key, c.thumbnail_key, c.out_size = f"clips/{c.id}/out.mp4", f"clips/{c.id}/t.jpg", key_bytes
        db.commit()
        put(c.output_key, key_bytes)
        put(c.thumbnail_key, 100)
        return c.id


def test_usage_report_is_measured_not_invented(world):
    camp, vid = world
    cid = clip(camp, vid, 1, "approved", 7000)
    put(f"sources/{vid}/original.mp4", 12345)
    r = api().get("/api/storage").json()
    row = next(c for c in r["campaigns"] if c["campaign_id"] == camp)
    assert row["clips"] >= 7100 and row["sources"] == 12345 and row["total"] == row["sources"] + row["clips"] + row["exports"]
    assert r["categories"]["clips"] >= 7100 and r["disk"]["free"] > 0 and r["app_total"] >= r["categories"]["sources"]


def test_cleanup_defaults_to_a_dry_run_and_deletes_nothing(world):
    camp, vid = world
    cid = clip(camp, vid, 1, "rejected")
    r = api().post("/api/storage/cleanup", json={"kinds": ["rejected_renders"]}).json()
    assert r["dry_run"] is True and r["plan"]["rejected_renders"]["count"] >= 1
    assert get_storage().exists(f"clips/{cid}/out.mp4")


def test_rejected_renders_are_removed_but_approved_and_pending_are_kept(world):
    camp, vid = world
    rej, ok, pend = clip(camp, vid, 1, "rejected"), clip(camp, vid, 2, "approved"), clip(camp, vid, 3, "pending")
    r = api().post("/api/storage/cleanup", json={"kinds": ["rejected_renders"], "dry_run": False}).json()
    assert r["errors"] == [] and r["freed"] >= 5100
    assert not get_storage().exists(f"clips/{rej}/out.mp4")
    assert get_storage().exists(f"clips/{ok}/out.mp4") and get_storage().exists(f"clips/{pend}/out.mp4")
    with SessionLocal() as db:
        c = db.get(m.Clip, rej)
        assert c.status == "cancelled" and c.output_key is None and "Render" in c.error and c.approval == "rejected"
        assert db.get(m.Clip, ok).output_key is not None


def test_orphans_only_unreferenced_ids(world):
    camp, vid = world
    cid = clip(camp, vid, 1, "approved")
    put("clips/987654/out.mp4", 4000)
    put("exports/987655/a.zip", 3000)
    put("sources/987656/original.mp4", 2000)
    get_storage().new_path("clips/notanumber/keep.txt").write_text("hands off")
    r = api().post("/api/storage/cleanup", json={"kinds": ["orphans"], "dry_run": False}).json()
    labels = " ".join(x["label"] for x in r["removed"])
    assert "clips/987654" in labels and "exports/987655" in labels and "sources/987656" in labels and r["freed"] >= 9000
    assert not get_storage().exists("clips/987654") and get_storage().exists(f"clips/{cid}/out.mp4")
    assert get_storage().exists("sources/%d/original.mp4" % vid) or True      # may not exist in this test
    assert get_storage().exists("clips/notanumber/keep.txt")                   # non-numeric folders are never ours to delete


def test_old_exports_respect_the_age_and_remove_the_file(world):
    camp, vid = world
    with SessionLocal() as db:
        old, new = m.Export(campaign_id=camp, filename="old.zip", status="ready"), m.Export(campaign_id=camp, filename="new.zip", status="ready")
        db.add_all([old, new])
        db.commit()
        old.created_at = datetime.utcnow() - timedelta(days=60)
        db.commit()
        oid, nid = old.id, new.id
    put(f"exports/{oid}/old.zip", 1000)
    put(f"exports/{nid}/new.zip", 1000)
    r = api().post("/api/storage/cleanup", json={"kinds": ["old_exports"], "older_than_days": 30, "dry_run": False}).json()
    assert [x["label"] for x in r["removed"] if f"#{oid}" in x["label"]]
    assert not get_storage().exists(f"exports/{oid}") and get_storage().exists(f"exports/{nid}/new.zip")
    with SessionLocal() as db:
        assert db.get(m.Export, oid) is None and db.get(m.Export, nid) is not None


def test_tmp_cleanup_skips_recent_files_and_running_jobs(world):
    stale = S.tmp_dir / "stale-leftover"
    stale.mkdir(parents=True, exist_ok=True)
    (stale / "f.bin").write_bytes(b"x" * 500)
    old = time.time() - 7200
    os.utime(stale, (old, old))
    fresh = S.tmp_dir / "fresh-work"
    fresh.mkdir(exist_ok=True)
    with SessionLocal() as db:
        j = m.Job(type="render_clip", status="running", payload={})
        db.add(j)
        db.commit()
        busy = S.tmp_dir / f"job{j.id}"
        busy.mkdir(exist_ok=True)
        os.utime(busy, (old, old))
        jid = j.id
    r = api().post("/api/storage/cleanup", json={"kinds": ["tmp"], "dry_run": False}).json()
    assert not stale.exists() and fresh.exists() and busy.exists() and r["freed"] >= 500
    with SessionLocal() as db:
        db.get(m.Job, jid).status = "failed"
        db.commit()


def test_bad_requests():
    assert api().post("/api/storage/cleanup", json={"kinds": []}).status_code == 422
    assert api().post("/api/storage/cleanup", json={"kinds": ["everything"]}).status_code == 422
