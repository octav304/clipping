from app.services.render import captions, presets
from app.services.render.engine import crop_geometry, plan_cuts, pwl_expr, remap_words

from .conftest import words


def total(keep):
    return sum(b - a for a, b in keep)


def test_no_cuts_when_disabled():
    assert plan_cuts(words("a b c d"), 10.0, {}) == [(0.0, 10.0)]


def test_silence_removal_shortens_only_long_pauses():
    ws = words("unu doi trei patru cinci șase", gap_after={2: 3.2})
    ln = ws[-1]["e"] + 0.3
    keep = plan_cuts(ws, ln, {"remove_silence": True, "silence_min": 1.0, "silence_keep": 0.35})
    assert len(keep) == 2
    assert 2.5 < ln - total(keep) < 3.2           # ~3.2s pause cut down to ~0.35s
    sw = words("unu doi trei", gap_after={1: 0.4})
    end = sw[-1]["e"] + 0.2
    assert plan_cuts(sw, end, {"remove_silence": True}) == [(0.0, end)]   # short pauses untouched
    tail = plan_cuts(sw, end + 2.0, {"remove_silence": True})
    assert len(tail) == 1 and tail[0][1] < end + 1.0                      # long silent tail is trimmed


def test_filler_removal_only_known_fillers():
    ws = words("deci uhm cred că eee e bine")
    keep = plan_cuts(ws, ws[-1]["e"] + 0.2, {"remove_fillers": True})
    kept = remap_words(ws, keep)
    texts = [w["w"] for w in kept]
    assert "uhm" not in texts and "eee" not in texts and "bine" in texts and "cred" in texts


def test_remap_words_is_monotonic_and_shifted():
    ws = words("unu doi trei patru cinci șase", gap_after={2: 3.2})
    keep = plan_cuts(ws, ws[-1]["e"] + 0.3, {"remove_silence": True})
    out = remap_words(ws, keep)
    assert [w["w"] for w in out] == [w["w"] for w in ws]
    assert all(b["s"] >= a["e"] - 1e-6 for a, b in zip(out, out[1:]))
    assert out[-1]["e"] < ws[-1]["e"] - 2.0


def test_crop_geometry_16x9_to_9x16_and_back():
    w, h, expr = crop_geometry(1920, 1080, 1080, 1920)
    assert h == 1080 and abs(w / h - 9 / 16) < 0.01 and w % 2 == 0 and h % 2 == 0
    w2, h2, _ = crop_geometry(1080, 1920, 1920, 1080)
    assert w2 == 1080 and abs(w2 / h2 - 16 / 9) < 0.02


def _ff_eval(expr: str, t: float) -> float:
    """Evaluate the tiny FFmpeg expression subset used by pwl_expr (if, lt, min, max)."""
    env = {"t": t, "lt": lambda x, y: 1.0 if x < y else 0.0, "gt": lambda x, y: 1.0 if x > y else 0.0,
           "min": min, "max": max, "if_": lambda c, x, y: x if c else y}
    return float(eval(expr.replace("if(", "if_("), {"__builtins__": {}}, env))


def test_pwl_expr_interpolates_and_holds_ends():
    e = pwl_expr([(0.0, 500.0), (2.0, 900.0)], 1.0, 300, 1500)
    assert _ff_eval(e, -1) == 500 and _ff_eval(e, 0) == 500
    assert abs(_ff_eval(e, 1.0) - 700) < 1e-6 and _ff_eval(e, 2.0) == 900 and _ff_eval(e, 50) == 900


def test_pwl_expr_single_point_and_clamping():
    e = pwl_expr([(0.0, 700.0)], 1.0, 300, 1500)
    assert _ff_eval(e, 0) == _ff_eval(e, 9) == 700
    low = pwl_expr([(0.0, 10.0), (1.0, 5000.0)], 1.0, 300, 1500)
    assert _ff_eval(low, 0) >= 300 and _ff_eval(low, 1) <= 1500   # kept inside the valid crop range


def test_ass_contains_romanian_and_karaoke_highlight():
    ws = words("Șoarecele țese ăsta în pădure acum")
    cap = presets.resolve_settings()["captions"]
    cap.update(enabled=True, animation="word_highlight", highlight_color="#FFE14D")
    ass = captions.build_ass(ws, cap, {"enabled": True, "text": "x"}, "Titlu: ce ți-ar plăcea", 1080, 1920, 10)
    assert "Dialogue:" in ass and "ȘOARECELE" in ass.upper() and "&H" in ass
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass


def test_ass_escapes_braces_and_backslashes():
    assert "{" not in captions.esc("a {b} c") or "\\{" in captions.esc("a {b} c")
    assert captions.ass_time(3661.5) == "1:01:01.50"
    assert captions.hex_to_ass("#FF0000").upper().endswith("0000FF") or "0000FF" in captions.hex_to_ass("#FF0000").upper()


def test_preset_resolution_merges_without_mutating_defaults():
    base = presets.resolve_settings()
    changed = presets.resolve_settings({"captions": {"size": 50}}, {"audio": {"normalize": False}})
    assert changed["captions"]["size"] == 50 and changed["audio"]["normalize"] is False
    assert presets.resolve_settings()["captions"]["size"] == base["captions"]["size"]
    assert presets.apply_caption_preset(presets.resolve_settings(), "clean")["captions"] is not None


def test_filtergraph_file_option_depends_on_ffmpeg_version():
    from app.services import media
    assert media.filter_complex_file_args("g.txt", major=6) == ["-filter_complex_script", "g.txt"]
    assert media.filter_complex_file_args("g.txt", major=7) == ["-/filter_complex", "g.txt"]
    assert media.filter_complex_file_args("g.txt", major=9) == ["-/filter_complex", "g.txt"]
    assert media.filter_complex_file_args("g.txt", major=None)[0] == "-/filter_complex"   # unknown/git build: assume new
