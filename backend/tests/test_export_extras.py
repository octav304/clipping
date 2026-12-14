import re
import subprocess

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import Campaign, Clip, SourceVideo
from app.services import cover, naming, platforms, subtitles
from app.utils import clip_filename

from .conftest import words


# ------------------------------------------------------------------ filename templates
@pytest.mark.parametrize("camp,creator,n", [("Money Talks", "Andrei", 1), ("Money Talks", "", 12), ("Ștefan & Țara", "Ă. B", 123)])
def test_default_template_reproduces_the_original_naming(camp, creator, n):
    stem = naming.render_stem(naming.DEFAULT_TEMPLATE, {"campaign": camp, "creator": creator, "n": n})
    assert stem + ".mp4" == clip_filename(camp, creator, n)


def test_template_tokens_and_number_formats():
    ctx = {"campaign": "Money Talks", "creator": "Andrei", "title": "De ce disciplina bate motivația!", "source": "Episode 12.mp4",
           "n": 7, "id": 42, "score": 87.4, "duration": 31.2, "date": "2026-12-12"}
    assert naming.render_stem("{date}_{campaign}_{n:02d}_s{score:.0f}", ctx) == "2026-12-12_money-talks_07_s87"
    assert naming.render_stem("{creator}-{title}-{id}", ctx) == "andrei-de-ce-disciplina-bate-motivatia-42"
    assert naming.render_stem("{source}_{n}", ctx) == "episode-12_7"
    assert naming.render_stem("{n}_{score}", ctx) == "7_87"          # bare numeric tokens never print 87.40000


@pytest.mark.parametrize("tpl,msg", [
    ("", "empty"), ("{campaign}", "{n} or {id}"), ("{n}_{bogus}", "Unknown placeholder {bogus}"), ("{n}{creator:>10}", "does not take a format"),
    ("{n!r}", "Conversions"), ("{n:%s}", "Unsupported number format"), ("{n", "Invalid template"), ("x" * 201 + "{n}", "too long"),
    ("{n.__class__}", "Unknown placeholder"), ("{0}{n}", "Unknown placeholder")])
def test_bad_templates_are_rejected_with_a_helpful_message(tpl, msg):
    with pytest.raises(naming.TemplateError, match=msg.replace("{", r"\{").replace("}", r"\}") if "{" in msg else msg):
        naming.validate_template(tpl)


def test_templates_can_never_escape_the_folder_or_use_odd_characters():
    for tpl in ("../../etc/{n}", "a/b\\c:{n}*?", "{n}/../x", "..{n}.."):
        stem = naming.render_stem(tpl, {"campaign": "x", "n": 3})
        assert "/" not in stem and "\\" not in stem and ".." not in stem and re.fullmatch(r"[A-Za-z0-9._-]+", stem), stem


def test_long_titles_are_shortened_at_a_word_boundary():
    t = naming.render_stem("{title}_{n}", {"title": "Why does this matter so much for your future?", "n": 1})
    assert t == "why-does-this-matter-so-much-for-your_1" and "fu" not in t.split("_")[0].split("-")[-1:]
    assert naming.render_stem("{title}_{n}", {"title": "Short title", "n": 2}) == "short-title_2"
    assert naming.render_stem("{title}_{n}", {"title": "x" * 60, "n": 3}) == "x" * 40 + "_3"      # no hyphen to cut at


def test_unique_names_get_a_suffix():
    used: set[str] = set()
    assert [naming.unique_name("clip", "mp4", used) for _ in range(3)] == ["clip.mp4", "clip-2.mp4", "clip-3.mp4"]
    assert naming.unique_name("CLIP", "mp4", used) == "CLIP-4.mp4"        # case-insensitive file systems


def test_profiles_apply_and_explicit_settings_win():
    assert platforms.resolve("small_file", {"resolution": None})["resolution"] == 720
    assert platforms.resolve("small_file", {"resolution": 1080, "crf": None})["resolution"] == 1080
    assert platforms.resolve(None, {"crf": 20}) == {"crf": 20}


# ------------------------------------------------------------------ subtitles
def test_cues_break_at_sentences_and_pauses_and_stay_readable():
    ws = words("Prima propoziție e aici. A doua începe acum și continuă destul de mult ca să depășească limita unei singure linii de text", gap_after={5: 0.0})
    cues = subtitles.build_cues(ws)
    assert cues[0]["text"] == "Prima propoziție e aici."
    for c in cues:
        assert all(len(line) <= 42 for line in c["text"].split("\n")) and c["text"].count("\n") <= 1
        assert c["end"] > c["start"]
    assert all(a["end"] <= b["start"] + 1e-6 for a, b in zip(cues, cues[1:]))
    paused = subtitles.build_cues(words("unu doi trei patru cinci șase", gap_after={2: 1.5}))
    assert [c["text"] for c in paused] == ["unu doi trei", "patru cinci șase"]


def test_a_sentence_split_only_for_length_does_not_leave_an_orphan_word():
    """Real case from the export: slow speech made the last word of a sentence run past max_dur and become its own cue."""
    ws = words("I remember the day I opened my first savings account and felt completely lost.", wps=1.45)
    cues = subtitles.build_cues(ws)
    assert all(len(c["text"].replace("\n", " ").split()) > 2 for c in cues), cues
    assert cues[-1]["text"].endswith("completely lost.") or cues[-1]["text"].endswith("lost.")
    # a genuine one-word sentence is still its own cue
    assert [c["text"] for c in subtitles.build_cues(words("Bine. Da."))] == ["Bine.", "Da."]


def test_very_short_cues_stay_on_screen_long_enough_without_overlapping():
    ws = [{"w": "Da.", "s": 0.0, "e": 0.2}, {"w": "Nu.", "s": 0.5, "e": 0.7}, {"w": "Poate.", "s": 3.0, "e": 3.4}]
    cues = subtitles.build_cues(ws)
    assert cues[0]["end"] - cues[0]["start"] >= 0.45 and cues[0]["end"] <= cues[1]["start"]
    assert cues[2]["end"] - cues[2]["start"] >= 0.79


def test_wrap_is_balanced():
    assert subtitles.wrap_lines("short") == "short"
    a, b = subtitles.wrap_lines("one two three four five six seven eight nine ten eleven twelve", 30).split("\n")
    assert abs(len(a) - len(b)) < 12


def test_srt_and_vtt_exact_format():
    cues = [{"start": 0.0, "end": 2.5, "text": "Salut & bine ai venit"}, {"start": 3661.5, "end": 3663.04, "text": "a\nb"}]
    assert subtitles.to_srt(cues) == "1\n00:00:00,000 --> 00:00:02,500\nSalut & bine ai venit\n\n2\n01:01:01,500 --> 01:01:03,040\na\nb\n\n"
    v = subtitles.to_vtt(cues)
    assert v.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:02.500\nSalut &amp; bine") and "01:01:01.500 --> 01:01:03.040" in v


def make_clip(**kw):
    with SessionLocal() as db:
        c = Campaign(name="Sub test")
        db.add(c)
        db.flush()
        v = SourceVideo(campaign_id=c.id, filename="talk.mp4", duration=600.0)
        db.add(v)
        db.flush()
        clip = Clip(campaign_id=c.id, video_id=v.id, number=1, title="t", start=kw.get("start", 100.0), end=kw.get("end", 130.0),
                    settings=kw.get("settings", {}), caption_words=kw["caption_words"])
        db.add(clip)
        db.commit()
        db.refresh(clip)
        return clip.id


def test_subtitle_times_follow_the_cuts_actually_made_in_the_video():
    """A 3.2 s pause is cut out of the video; the subtitle after it must start earlier by the removed time."""
    abs_words = words("Înainte de pauză vorbesc eu. După pauză continui", start=100.0, gap_after={4: 3.2})
    cid = make_clip(caption_words=abs_words, settings={"audio": {"remove_silence": True, "silence_min": 1.0, "silence_keep": 0.35}})
    with SessionLocal() as db:
        clip = db.get(Clip, cid)
        out = subtitles.output_words(db, clip, 600.0)
        plain = subtitles.output_words(db, db.get(Clip, make_clip(caption_words=abs_words, settings={"audio": {"remove_silence": False}})), 600.0)
    assert out[0]["s"] == pytest.approx(0.0, abs=0.01) and plain[0]["s"] == pytest.approx(0.0, abs=0.01)
    after_cut, after_plain = out[5]["s"], plain[5]["s"]            # first word after the pause
    assert after_plain - after_cut == pytest.approx(3.2 - 0.35, abs=0.15), (after_plain, after_cut)
    assert all(a["e"] <= b["s"] + 1e-6 for a, b in zip(out, out[1:]))


# ------------------------------------------------------------------ cover
def test_frame_score_prefers_sharp_and_well_lit():
    rng = np.random.default_rng(1)
    sharp = rng.integers(60, 200, (480, 270), dtype=np.uint8)
    dark = (sharp // 12).astype(np.uint8)
    flat = np.full((480, 270), 128, np.uint8)
    assert cover.frame_score(sharp) > cover.frame_score(dark) and cover.frame_score(sharp) > cover.frame_score(flat) * 50


def test_cover_picker_finds_the_sharp_part_and_extracts_a_jpeg(tmp_path):
    src = tmp_path / "v.mp4"
    # 0–4 s heavily blurred, 4–8 s sharp
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=25:d=8", "-vf",
                    "gblur=sigma=25:enable='lt(t,4)'", "-c:v", "libx264", str(src)], check=True)
    t = cover.pick_cover_time(src, 8.0)
    assert 4.0 <= t <= 7.6, t
    jpg = cover.extract_cover(src, t, tmp_path / "c.jpg")
    info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height", "-of", "csv=p=0", str(jpg)],
                          capture_output=True, text=True).stdout.strip()
    assert info.startswith("mjpeg,270,480"), info


# ------------------------------------------------------------------ API
def test_export_api_validation_and_helpers():
    api = TestClient(__import__("app.main", fromlist=["app"]).app)       # no lifespan: no background workers
    p = api.get("/api/exports/profiles").json()
    assert {x["id"] for x in p["profiles"]} == {"upload", "high_quality", "small_file"} and p["default_template"] == naming.DEFAULT_TEMPLATE
    ok = api.post("/api/exports/check-template", json={"template": "{campaign}_{creator}_clip_{n:03d}"}).json()
    assert ok == {"ok": True, "example": "money-talks_andrei_clip_007.mp4"}
    bad = api.post("/api/exports/check-template", json={"template": "{nope}{n}"}).json()
    assert bad["ok"] is False and "Unknown placeholder" in bad["error"]
    r = api.post("/api/exports", json={"clip_ids": [1], "filename_template": "no_unique_token"})
    assert r.status_code == 422 and "{n} or {id}" in r.json()["detail"]
    assert api.post("/api/exports", json={}).status_code == 422
