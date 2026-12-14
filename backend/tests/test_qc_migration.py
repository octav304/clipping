"""Technical QC (real measurements), its compliance integration, and the in-place DB migration."""
import subprocess
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import inspect, text

from app.db import SessionLocal, engine, ensure_columns
from app.services import qc
from app.services.compliance import check_clip


def ff(*args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("qc")
    pic = ["-f", "lavfi", "-i", "testsrc2=s=240x426:r=25:d=6"]
    # 1) known tone: 1 kHz, amplitude 0.1 (sine's fixed 0.125 × volume 0.8) in BOTH channels, built with amerge so no upmix scaling applies.
    #    EBU R128: L = -0.691 + 10·log10(Σ meansquare·G) and K-weighting gain at 1 kHz ≈ +0.691 dB, so L = 10·log10(2 · 0.1²/2) = -20.0 LUFS
    ff(*pic, "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=6", "-filter_complex", "[1:a]volume=0.8,asplit=2[l][r];[l][r]amerge=inputs=2[a]",
       "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-c:a", "pcm_s16le", "-shortest", d / "tone.mkv")
    # 2) 1.5 s black picture first; audio = 3 s tone then 3 s digital silence
    ff("-f", "lavfi", "-i", "color=c=black:s=240x426:r=25:d=1.5", "-f", "lavfi", "-i", "testsrc2=s=240x426:r=25:d=4.5",
       "-f", "lavfi", "-i", "sine=f=300:r=48000:d=3", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=3",
       "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v];[2:a][3:a]concat=n=2:v=0:a=1[a]", "-map", "[v]", "-map", "[a]",
       "-c:v", "libx264", "-c:a", "aac", "-t", 6, d / "black_silence.mp4")
    # 3) 6 s picture but only 2 s of audio (audio track ends early)
    ff(*pic, "-f", "lavfi", "-i", "sine=f=500:r=48000:d=2", "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-c:a", "aac", d / "short_audio.mkv")
    # 4) picture only
    ff(*pic, "-c:v", "libx264", d / "no_audio.mp4")
    return d


def test_loudness_matches_the_analytic_value(clips):
    r = qc.analyze(clips / "tone.mkv", expect_audio=True, expected_duration=6.0, target_lufs=-20.0)
    assert abs(r["metrics"]["lufs"] - (-20.0)) < 0.3, r["metrics"]
    assert abs(r["metrics"]["true_peak"] - (-20.0)) < 0.7
    assert r["ok"] and r["errors"] == 0
    assert abs(qc.measure_lufs(clips / "tone.mkv", 1.0, 3.0) - (-20.0)) < 0.3
    off = qc.analyze(clips / "tone.mkv", expect_audio=True, expected_duration=6.0, target_lufs=-14.0)
    assert any(i["id"] == "loudness" and i["severity"] == "warn" for i in off["issues"])


def test_black_frames_and_silence_are_measured(clips):
    r = qc.analyze(clips / "black_silence.mp4", expect_audio=True, expected_duration=6.0, target_lufs=None)
    m = r["metrics"]
    assert 1.3 < m["black_longest"] < 1.7 and 2.7 < m["silence_longest"] < 3.3 and 0.4 < m["silence_ratio"] < 0.6, m
    sev = {i["id"]: i["severity"] for i in r["issues"]}
    assert sev["black"] == "error" and sev["silence"] == "warn" and r["ok"] is False and r["errors"] == 1


def test_audio_that_ends_early_is_an_error(clips):
    r = qc.analyze(clips / "short_audio.mkv", expect_audio=True, expected_duration=6.0, target_lufs=None)
    audio_issue = next(i for i in r["issues"] if i["id"] == "audio")
    assert audio_issue["severity"] == "error" and "ends after" in audio_issue["detail"]


def test_missing_audio_is_an_error_only_if_the_source_had_audio(clips):
    had = qc.analyze(clips / "no_audio.mp4", expect_audio=True, expected_duration=6.0, target_lufs=-16)
    assert any(i["id"] == "audio" and i["severity"] == "error" for i in had["issues"])
    silent_source = qc.analyze(clips / "no_audio.mp4", expect_audio=False, expected_duration=6.0, target_lufs=-16)
    assert silent_source["ok"] and not any(i["id"] == "audio" for i in silent_source["issues"])


def test_wrong_rendered_length_is_an_error(clips):
    r = qc.analyze(clips / "tone.mkv", expect_audio=True, expected_duration=9.0, target_lufs=None)
    assert any(i["id"] == "length" and i["severity"] == "error" for i in r["issues"])


def test_evaluate_thresholds_pure():
    base = dict(duration=30, expected_duration=30, expect_audio=True, has_audio=True, target_lufs=-16)
    ok = qc.evaluate({"lufs": -16.4, "true_peak": -2.0, "black_longest": 0, "freeze_longest": 0, "silence_longest": 0.5, "silence_ratio": 0.02}, **base)
    assert all(i["severity"] == "ok" for i in ok)
    bad = qc.evaluate({"lufs": None, "true_peak": 0.2, "black_longest": 0.5, "freeze_longest": 3.0, "silence_longest": 4.0, "silence_total": 4.0,
                       "silence_ratio": 0.13}, **base)
    s = {i["id"]: i["severity"] for i in bad}
    assert s["loudness"] == "warn" and s["peak"] == "warn" and s["black"] == "warn" and s["freeze"] == "warn" and s["silence"] == "warn"


def test_parse_report_handles_silence_running_to_the_end_and_inf():
    txt = "[silencedetect @ 0x1] silence_start: 4.5\n  I:         -inf LUFS\n"
    m = qc.parse_ffmpeg_report(txt, 6.0)
    assert abs(m["silence_longest"] - 1.5) < 1e-6 and m["lufs"] is None


# --------------------------------------------------------------- compliance
def camp():
    return NS(min_duration=15, max_duration=45, aspect_ratio="9:16", hashtags=[], mentions=[], allowed_source="", requirements="")


def clip(qc_report):
    return NS(status="ready", out_duration=30.0, out_width=1080, out_height=1920, start=0, end=30, post_text="", manual_checks={},
              video=NS(source_confirmed=True), qc=qc_report)


def test_qc_errors_fail_compliance_but_warnings_do_not():
    err = {"issues": [{"severity": "error", "label": "Black frames", "detail": "1.5s"}], "warnings": 0}
    r = check_clip(None, camp(), clip(err))
    assert r["status"] == "fail" and any(c["id"] == "tech" and c["status"] == "fail" and "Black frames" in c["detail"] for c in r["checks"])
    warn = {"issues": [{"severity": "warn", "label": "Silence", "detail": "x"}], "warnings": 1}
    assert check_clip(None, camp(), clip(warn))["status"] == "pass"
    assert not any(c["id"] == "tech" for c in check_clip(None, camp(), clip(None))["checks"])     # older clips: no claim either way
    assert not any(c["id"] == "tech" for c in check_clip(None, camp(), clip({"error": "x", "issues": []}))["checks"])


# ---------------------------------------------------------------- migration
def test_ensure_columns_upgrades_an_old_database_in_place():
    with SessionLocal() as db:
        db.execute(text("INSERT INTO campaigns (name, creator, description, requirements, hashtags, mentions, min_duration, max_duration, "
                        "preferred_duration, aspect_ratio, target_clips, allowed_source, status, created_at, updated_at) VALUES "
                        "('old', '', '', '', '[]', '[]', 10, 60, 30, '9:16', 5, '', 'active', '2026-01-01', '2026-01-01')"))
        db.commit()
    with engine.begin() as c:                                    # simulate a database written by the previous version
        c.execute(text("ALTER TABLE clips DROP COLUMN qc"))
        c.execute(text("ALTER TABLE clips DROP COLUMN cover_time"))
    assert "qc" not in {c["name"] for c in inspect(engine).get_columns("clips")}
    added = ensure_columns()
    assert {"clips.qc", "clips.cover_time"} <= set(added)
    assert {"qc", "cover_time"} <= {c["name"] for c in inspect(engine).get_columns("clips")}
    assert ensure_columns() == []                                # idempotent
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM campaigns WHERE name='old'")).scalar() == 1   # data survived
