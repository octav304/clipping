"""Manual moments, split and duplicate."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.db import SessionLocal
from tests.conftest import words


def api():
    return TestClient(__import__("app.main", fromlist=["app"]).app)


@pytest.fixture()
def world():
    ws = words("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon", wps=1.0)
    for w in ws:
        w["s"] = round(w["s"] + 10, 3)
        w["e"] = round(w["e"] + 10, 3)
    with SessionLocal() as db:
        camp = m.Campaign(name="MS", creator="x", hashtags=["#t"])
        db.add(camp)
        db.commit()
        v = m.SourceVideo(campaign_id=camp.id, filename="a.mp4", import_status="done", duration=100, width=1920, height=1080, fps=30,
                          has_audio=True, storage_key="x/a.mp4")
        db.add(v)
        db.commit()
        db.add(m.Transcript(video_id=v.id, segments=[{"id": 0, "start": 10, "end": 30, "text": " ".join(w["w"] for w in ws), "words": ws}],
                            provider="import", word_timing="exact"))
        db.commit()
        yield camp.id, v.id, ws


def test_manual_moment_snaps_to_whole_words_and_has_no_ai_score(world):
    camp, vid, ws = world
    r = api().post(f"/api/videos/{vid}/moments", json={"start": 14.4, "end": 20.3})
    assert r.status_code == 201
    c = r.json()
    assert c["provider"] == "manual" and c["score"] == 0 and c["recommended"] is False and c["status"] == "approved"
    assert c["start"] <= 14.0 and c["end"] >= 20.3                      # widened outwards, never cutting a word
    assert c["title"].startswith("epsilon") or c["title"].split()[0] in {w["w"] for w in ws}
    r2 = api().post(f"/api/videos/{vid}/moments", json={"start": 14.4, "end": 20.3, "snap_to_words": False, "title": "Mine", "approve": False})
    assert r2.json()["start"] == 14.4 and r2.json()["title"] == "Mine" and r2.json()["status"] == "pending"


def test_manual_moment_validation(world):
    _, vid, _ = world
    assert api().post(f"/api/videos/{vid}/moments", json={"start": 10, "end": 11}).status_code == 422       # too short
    assert api().post(f"/api/videos/{vid}/moments", json={"start": 50, "end": 150}).status_code == 422      # past the end
    assert api().post(f"/api/videos/{vid}/moments", json={"start": 5, "end": 1}).status_code == 422
    assert api().post("/api/videos/999999/moments", json={"start": 1, "end": 9}).status_code == 404


def make_clip(camp, vid, **kw):
    with SessionLocal() as db:
        c = m.Clip(campaign_id=camp, video_id=vid, number=kw.pop("number", 1), title="Orig", start=10, end=30, settings={"title": {"text": "Hook!"}},
                   status="ready", approval="approved", **kw)
        db.add(c)
        db.commit()
        return c.id


def test_split_makes_two_clips_with_partitioned_words(world):
    camp, vid, ws = world
    cid = make_clip(camp, vid, caption_words=ws)
    r = api().post(f"/api/clips/{cid}/split", json={"at": 20})
    assert r.status_code == 200, r.text
    a, b = r.json()
    assert (a["start"], a["end"]) == (10, 20) and (b["start"], b["end"]) == (20, 30)
    assert a["title"] == "Orig (part 1)" and b["title"] == "Orig (part 2)" and a["id"] == cid and b["id"] != cid
    assert a["approval"] == b["approval"] == "pending" and b["number"] == 2
    with SessionLocal() as db:
        ca, cb = db.get(m.Clip, a["id"]), db.get(m.Clip, b["id"])
        assert all(w["s"] < 20 for w in ca.caption_words) and all(w["s"] >= 20 for w in cb.caption_words)
        assert len(ca.caption_words) + len(cb.caption_words) == len(ws)
        assert ca.settings["title"]["text"] == "Hook!" and cb.settings["title"]["text"] == ""
        jobs = list(db.scalars(select(m.Job).where(m.Job.type == "render_clip", m.Job.ref_id.in_((ca.id, cb.id)), m.Job.status == "queued")))
        assert {j.ref_id for j in jobs} == {ca.id, cb.id}


def test_split_rejects_cuts_that_leave_a_tiny_part(world):
    camp, vid, _ = world
    cid = make_clip(camp, vid)
    for at in (10, 11, 12.9, 27.5, 30, 99):
        assert api().post(f"/api/clips/{cid}/split", json={"at": at}).status_code == 422, at
    assert api().post("/api/clips/999999/split", json={"at": 20}).status_code == 404


def test_duplicate_copies_settings_independently_and_can_restyle(world):
    camp, vid, ws = world
    cid = make_clip(camp, vid, caption_words=ws)
    r = api().post(f"/api/clips/{cid}/duplicate", json={"settings": {"captions": {"enabled": False}}})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["id"] != cid and d["title"] == "Orig (variant)" and (d["start"], d["end"]) == (10, 30) and d["status"] == "queued"
    with SessionLocal() as db:
        orig, dup = db.get(m.Clip, cid), db.get(m.Clip, d["id"])
        assert dup.settings["captions"]["enabled"] is False
        assert "captions" not in orig.settings or orig.settings["captions"].get("enabled") is not False   # original untouched
        assert dup.candidate_id is None and dup.caption_words == ws
        preset = db.scalar(select(m.Preset).limit(1))
    if preset:
        r = api().post(f"/api/clips/{cid}/duplicate", json={"preset_id": preset.id, "title": "Other look"})
        assert r.status_code == 201 and r.json()["title"] == "Other look" and r.json()["preset_id"] == preset.id
    assert api().post(f"/api/clips/{cid}/duplicate", json={"preset_id": 999999}).status_code == 404
