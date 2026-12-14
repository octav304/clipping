"""Real FFmpeg runs of the branding / music filter graph, checked by measuring the output."""
import subprocess

import numpy as np
import pytest

from app.services.render import engine

FF = "ffmpeg"
W, H, DUR = 360, 640, 6.0


def ff(*args):
    r = subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("bm")
    # picture: flat grey so overlays are unambiguous; audio: 300 Hz "speech" for 3 s then silence
    ff("-f", "lavfi", "-i", f"color=c=0x303030:s={W}x{H}:r=25:d={DUR}", "-f", "lavfi", "-i", f"sine=f=300:r=48000:d=3",
       "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=3",
       "-filter_complex", "[1:a]volume=6,aformat=channel_layouts=mono[s];[s][2:a]concat=n=2:v=0:a=1[a]",
       "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-c:a", "aac", "-t", DUR, d / "speech.mp4")
    ff("-f", "lavfi", "-i", f"color=c=0x303030:s={W}x{H}:r=25:d={DUR}", "-f", "lavfi", "-i", "sine=f=300:r=48000:d=3",
       "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=3",
       "-filter_complex", "[1:a]volume=0.25,aformat=channel_layouts=mono[s];[s][2:a]concat=n=2:v=0:a=1[a]",
       "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-c:a", "aac", "-t", DUR, d / "quiet.mp4")
    ff("-f", "lavfi", "-i", f"color=c=0x303030:s={W}x{H}:r=25:d={DUR}", "-c:v", "libx264", "-t", DUR, d / "silent.mp4")
    ff("-f", "lavfi", "-i", "color=c=red:s=100x100,format=rgba", "-frames:v", 1, d / "logo.png")
    ff("-f", "lavfi", "-i", "sine=f=1000:r=48000:d=4", "-c:a", "pcm_s16le", d / "music.wav")  # 4 s: must loop to cover 6 s
    return d


def run_graph(media, src, *, branding=None, music=None, has_audio=True, logo=False, with_music=False, name="out.mp4"):
    vg = f"[0:v]scale={W}:{H},setsar=1[vl]"
    nxt, li, mi = 1, None, None
    inputs = ["-ss", 0, "-t", DUR, "-i", media / src]
    if logo:
        inputs += ["-loop", 1, "-framerate", 25, "-i", media / "logo.png"]
        li, nxt = nxt, nxt + 1
    if with_music:
        inputs += ["-stream_loop", -1, "-i", media / "music.wav"]
        mi = nxt
    script, maps = engine.build_filter_script(
        video_graph=vg, keep=[(0.0, DUR)], audio={"normalize": False}, has_audio=has_audio, ass_name=None, out_fps=25, out_len=DUR,
        ow=W, oh=H, branding=branding, music=music if with_music else None, logo_input=li, music_input=mi)
    (media / "g.txt").write_text(script)
    out = media / name
    ff(*inputs, "-filter_complex_script", media / "g.txt", *maps, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", DUR, out)
    return out, script


def frame(path, t):
    r = subprocess.run([FF, "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(H, W, 3)


def audio(path):
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-vn", "-f", "f32le", "-ac", "1", "-ar", "48000", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.float32)


def band_db(x, t0, t1, freq, half=80):
    seg = x[int(t0 * 48000):int(t1 * 48000)]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2 / len(seg) ** 2   # normalised: window length must not matter
    fr = np.fft.rfftfreq(len(seg), 1 / 48000)
    e = spec[(fr > freq - half) & (fr < freq + half)].sum()
    return 10 * np.log10(e + 1e-12)


def is_red(px):
    return px[0] > 200 and px[1] < 60 and px[2] < 60


def is_yellow(px):
    return px[0] > 200 and px[1] > 170 and px[2] < 90


def test_logo_lands_in_the_requested_corner_and_respects_opacity(media):
    b = {"logo": {"enabled": True, "position": "top_left", "size": 0.3, "opacity": 1.0, "margin": 0.05, "show": "always"}}
    out, _ = run_graph(media, "speech.mp4", branding=b, logo=True, name="logo_tl.mp4")
    f = frame(out, 1.0)
    m = int(round(W * 0.05))
    assert is_red(f[m + 20, m + 20]), f[m + 20, m + 20]          # inside the logo
    assert not is_red(f[H - 40, W - 40])                          # opposite corner untouched
    assert not is_red(f[m + 20, W // 2 + 40])
    b["logo"]["position"] = "bottom_right"
    out2, _ = run_graph(media, "speech.mp4", branding=b, logo=True, name="logo_br.mp4")
    f2 = frame(out2, 1.0)
    assert is_red(f2[H - m - 20, W - m - 20]) and not is_red(f2[m + 20, m + 20])
    b["logo"]["opacity"] = 0.4
    out3, _ = run_graph(media, "speech.mp4", branding=b, logo=True, name="logo_half.mp4")
    px = frame(out3, 1.0)[H - m - 20, W - m - 20].astype(int)   # logo is bottom_right here
    assert 70 < px[0] < 160 and px[1] < 80                          # blended with the grey background, not solid red


def test_logo_show_first_seconds_only(media):
    b = {"logo": {"enabled": True, "position": "top_left", "size": 0.3, "opacity": 1.0, "margin": 0.05, "show": "first", "seconds": 2.0}}
    out, _ = run_graph(media, "speech.mp4", branding=b, logo=True, name="logo_first.mp4")
    m = int(round(W * 0.05))
    assert is_red(frame(out, 1.0)[m + 20, m + 20])
    assert not is_red(frame(out, 4.0)[m + 20, m + 20])


def test_progress_bar_grows_with_time(media):
    b = {"progress_bar": {"enabled": True, "color": "#FFD700", "height": 12, "position": "bottom", "opacity": 1.0}}
    out, _ = run_graph(media, "speech.mp4", branding=b, name="bar.mp4")

    def width_fraction(t):
        row = frame(out, t)[H - 3]
        return sum(is_yellow(p) for p in row) / W

    f1, f3, f55 = width_fraction(1.5), width_fraction(3.0), width_fraction(5.5)
    assert 0.18 < f1 < 0.32, f1                                    # ≈ 1.5/6 = 25 %
    assert 0.42 < f3 < 0.58, f3                                    # ≈ 50 %
    assert f55 > 0.85, f55
    assert not is_yellow(frame(out, 3.0)[H // 2, W // 2])         # only the bottom strip
    top = {"progress_bar": {"enabled": True, "color": "#FFD700", "height": 12, "position": "top", "opacity": 1.0}}
    out2, _ = run_graph(media, "speech.mp4", branding=top, name="bar_top.mp4")
    assert is_yellow(frame(out2, 3.0)[2, 10]) and not is_yellow(frame(out2, 3.0)[H - 3, 10])


def test_unknown_logo_position_is_rejected():
    with pytest.raises(ValueError, match="Unknown logo position"):
        engine.video_overlays("vf", ow=W, oh=H, out_len=5, out_fps=25, branding={"logo": {"enabled": True, "position": "middle-ish"}}, logo_input=1)


def render_music(media, src, duck_db, *, normalize=True, duck=True, name="m.mp4"):
    from app.services import qc
    speech_lufs = None if normalize else qc.measure_lufs(media / src, 0, DUR)
    music = {"enabled": True, "level_db": -12.0, "fade_in": 0.2, "fade_out": 1.0, "duck": duck, "duck_db": duck_db}
    script, maps = engine.build_filter_script(
        video_graph=f"[0:v]scale={W}:{H},setsar=1[vl]", keep=[(0.0, DUR)], audio={"normalize": normalize, "target_lufs": -16}, has_audio=True,
        ass_name=None, out_fps=25, out_len=DUR, ow=W, oh=H, music=music, music_input=1, speech_lufs=speech_lufs)
    (media / "g.txt").write_text(script)
    out = media / name
    ff("-ss", 0, "-t", DUR, "-i", media / src, "-stream_loop", -1, "-i", media / "music.wav", "-filter_complex_script", media / "g.txt", *maps,
       "-c:v", "libx264", "-c:a", "aac", "-t", DUR, out)
    return out, script


SPEECH_WIN, QUIET_WIN = (1.0, 2.0), (3.8, 4.8)   # equal lengths; clear of fades and of the loop point at 4 s


def reduction(x):
    return band_db(x, *QUIET_WIN, 1000) - band_db(x, *SPEECH_WIN, 1000)


def test_music_loops_and_covers_the_whole_clip(media):
    out, _ = render_music(media, "speech.mp4", 8.0, name="loop.mp4")
    x = audio(out)
    assert abs(len(x) / 48000 - DUR) < 0.15                                          # 4 s track looped to fill 6 s
    assert band_db(x, 5.0, 5.4, 1000) > band_db(x, 5.0, 5.4, 3000) + 20              # music audible in the looped part (4–6 s)
    assert band_db(x, *SPEECH_WIN, 300) > band_db(x, *QUIET_WIN, 300) + 25           # speech present, then gone


def test_without_ducking_the_music_level_is_constant(media):
    out, script = render_music(media, "speech.mp4", 8.0, duck=False, name="noduck.mp4")
    assert "sidechaincompress" not in script
    assert abs(reduction(audio(out))) < 1.5


@pytest.mark.parametrize("requested", [4.0, 8.0, 14.0])
@pytest.mark.parametrize("normalize", [True, False])
def test_duck_depth_matches_the_setting_whatever_the_source_loudness(media, requested, normalize):
    """The "duck_db" control must mean what it says: ±1.5 dB, for a loud (-6 LUFS) and a very quiet (-34 LUFS) source,
    with loudness normalisation on (known level) and off (level measured first)."""
    for src in ("speech.mp4", "quiet.mp4"):
        out, script = render_music(media, src, requested, normalize=normalize, name=f"d_{src}")
        assert "sidechaincompress" in script
        got = reduction(audio(out))
        assert abs(got - requested) < 1.5, (src, normalize, requested, got)


def test_duck_threshold_is_monotonic_and_bounded():
    ts = [engine.duck_threshold(d) for d in (1, 4, 8, 12, 20, 24)]
    assert all(a > b for a, b in zip(ts, ts[1:])) and 0.000977 <= min(ts) and max(ts) <= 1.0
    assert engine.duck_threshold(-5) == engine.duck_threshold(1) and engine.duck_threshold(99) == engine.duck_threshold(24)


def test_music_level_is_relative_to_speech_not_to_track_mastering(media):
    out_quiet, _ = run_graph(media, "speech.mp4", music={"enabled": True, "level_db": -30.0, "duck": False}, with_music=True, name="m30.mp4")
    out_loud, _ = run_graph(media, "speech.mp4", music={"enabled": True, "level_db": -10.0, "duck": False}, with_music=True, name="m10.mp4")
    d = band_db(audio(out_loud), 3.6, 4.4, 1000) - band_db(audio(out_quiet), 3.6, 4.4, 1000)
    assert 17 < d < 23, d                                           # 20 dB requested


def test_music_on_a_silent_source_gives_a_music_only_track(media):
    out, _ = run_graph(media, "silent.mp4", music={"enabled": True, "level_db": -12.0, "duck": True}, has_audio=False, with_music=True,
                       name="musiconly.mp4")
    x = audio(out)
    assert len(x) / 48000 > 5.5 and band_db(x, 1.5, 3.5, 1000) > -60


def test_no_music_no_logo_graph_is_unchanged(media):
    _, script = run_graph(media, "speech.mp4", name="plain.mp4")
    assert "amix" not in script and "overlay" not in script and "[af]" in script
