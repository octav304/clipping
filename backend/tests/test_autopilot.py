"""Autopilot: endpoint validation and the final 'pick & render' step (the heavy steps are covered elsewhere)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.db import SessionLocal
from app.jobs import handlers_ai
from app.jobs.queue import JobContext


class FakeCtx:
    def __init__(self, payload):
        self.payload, self.logs = payload, []

    def log(self, msg):
        self.logs.append(msg)

    def progress(self, *a, **k):
        pass


@pytest.fixture()
def world():
    with SessionLocal() as db:
        camp = m.Campaign(name="AP", creator="x", min_duration=10, max_duration=60, preferred_duration=30, target_clips=3)
        db.add(camp)
        db.commit()
        v = m.SourceVideo(campaign_id=camp.id, filename="a.mp4", import_status="done", duration=600, width=1920, height=1080,
                          fps=30, has_audio=True, storage_key="x/a.mp4")
        db.add(v)
        db.commit()
        yield camp.id, v.id


def cand(db, camp, vid, start, end, score, rec, status="pending"):
    c = m.Candidate(campaign_id=camp, video_id=vid, start=start, end=end, score=score, recommended=rec, status=status, title=f"c{start}")
    db.add(c)
    db.commit()
    return c.id


def api():
    return TestClient(__import__("app.main", fromlist=["app"]).app)


def test_no_llm_configured_is_refused_up_front(world):
    camp, vid = world
    r = api().post(f"/api/campaigns/{camp}/autopilot", json={})
    assert r.status_code == 412 and "LLM" in r.json()["detail"]


def test_unknown_video_and_empty_campaign(world):
    camp, vid = world
    assert api().post(f"/api/campaigns/{camp}/autopilot", json={"video_ids": [999999]}).status_code == 404
    with SessionLocal() as db:
        empty = m.Campaign(name="E", creator="x")
        db.add(empty)
        db.commit()
        eid = empty.id
    r = api().post(f"/api/campaigns/{eid}/autopilot", json={})
    assert r.status_code == 409


def test_videos_that_already_have_work_are_skipped_unless_selected(world):
    camp, vid = world
    with SessionLocal() as db:
        cand(db, camp, vid, 0, 30, 70, True)
    r = api().post(f"/api/campaigns/{camp}/autopilot", json={"llm_provider": "rules"})
    assert r.status_code == 409 and "already has moments" in r.json()["detail"]


def run_select(vid, **payload):
    return handlers_ai.autopilot_select(FakeCtx({"video_id": vid, "generate": False, **payload}))


def test_select_approves_best_recommended_only_and_respects_limit(world):
    camp, vid = world
    with SessionLocal() as db:
        a = cand(db, camp, vid, 0, 30, 60, True)
        b = cand(db, camp, vid, 100, 130, 80, True)
        c = cand(db, camp, vid, 200, 230, 70, True)
        d = cand(db, camp, vid, 300, 330, 99, False)        # high score but NOT recommended → left for the human
        rej = cand(db, camp, vid, 400, 430, 90, True, status="rejected")
    out = run_select(vid, max_clips_per_video=2)
    assert out["approved"] == 2
    with SessionLocal() as db:
        st = {c.id: c.status for c in db.scalars(select(m.Candidate).where(m.Candidate.video_id == vid))}
    assert st[b] == st[c] == "approved" and st[a] == "pending" and st[d] == "pending" and st[rej] == "rejected"


def test_select_min_score_and_overlap_and_nothing_to_pick(world):
    camp, vid = world
    with SessionLocal() as db:
        keep = cand(db, camp, vid, 0, 30, 90, True, status="generated")
        overlap = cand(db, camp, vid, 20, 50, 85, True)
        low = cand(db, camp, vid, 100, 130, 30, True)
        ok = cand(db, camp, vid, 200, 230, 75, True)
    out = run_select(vid, min_score=50)
    assert out["approved"] == 1
    with SessionLocal() as db:
        st = {c.id: c.status for c in db.scalars(select(m.Candidate).where(m.Candidate.video_id == vid))}
    assert st[ok] == "approved" and st[overlap] == "pending" and st[low] == "pending" and st[keep] == "generated"
    with pytest.raises(RuntimeError, match="none reached the minimum score|no usable moments"):
        run_select(vid, min_score=50)          # nothing left that qualifies


def test_select_fails_clearly_when_analysis_found_nothing(world):
    _, vid = world
    with pytest.raises(RuntimeError, match="no usable moments"):
        run_select(vid)


def test_generate_creates_clips_and_render_jobs(world):
    camp, vid = world
    with SessionLocal() as db:
        cand(db, camp, vid, 0, 30, 70, True)
    out = handlers_ai.autopilot_select(FakeCtx({"video_id": vid, "generate": True}))
    assert out["approved"] == 1 and len(out["clips"]) == 1
    with SessionLocal() as db:
        jobs = list(db.scalars(select(m.Job).where(m.Job.type == "render_clip", m.Job.ref_id == out["clips"][0])))
        assert len(jobs) == 1 and jobs[0].status == "queued"
