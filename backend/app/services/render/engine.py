"""Clip rendering: one FFmpeg pass per clip.

reframe/layout → (optional) silence/filler cuts → ASS captions + title → denoise/loudnorm → encode.
Only the needed segment is decoded (input seek). Face analysis is limited to that segment.
"""
from __future__ import annotations

import copy
import shutil
from pathlib import Path
from typing import Any

from ...config import BACKEND_ROOT, get_settings
from ...jobs.queue import JobContext
from .. import media
from . import captions as cap_mod, face as face_mod
from .presets import resolve_settings

S = get_settings()
FONTS_DIR = BACKEND_ROOT / "assets" / "fonts"


# ------------------------------------------------------------------ helpers
def ff_path(p: Path | str) -> str:
    """Escape a path for use inside a filtergraph option value."""
    s = str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    return s


def pwl_expr(points: list[tuple[float, float]], px_scale: float, lo: float, hi: float) -> str:
    """Piecewise-linear expression of `t` through (time, centre_fraction) points, returning crop-left in px."""
    def val(c: float) -> str:
        return f"{max(lo, min(hi, c * px_scale)):.2f}"

    if len(points) == 1:
        return val(points[0][1])
    expr = val(points[-1][1])
    for (t0, c0), (t1, c1) in reversed(list(zip(points, points[1:]))):
        v0, v1 = val(c0), val(c1)
        if abs(float(v1) - float(v0)) < 0.01:
            seg = v0
        else:
            seg = f"{v0}+({v1}-{v0})*(t-{t0:.3f})/{max(t1 - t0, 1e-3):.3f}"
        expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"
    return f"if(lt(t,{points[0][0]:.3f}),{val(points[0][1])},{expr})"


def crop_geometry(src_w: int, src_h: int, tw: float, th: float) -> tuple[int, int, str]:
    """Largest crop with target aspect inside the source. Returns (cw, ch, moving_axis 'x'|'y')."""
    t_ar, s_ar = tw / th, src_w / src_h
    if s_ar >= t_ar:
        ch = src_h
        cw = int(round(ch * t_ar / 2) * 2)
        return min(cw, src_w - src_w % 2), ch - ch % 2, "x"
    cw = src_w - src_w % 2
    ch = int(round(cw / t_ar / 2) * 2)
    return cw, min(ch, src_h - src_h % 2), "y"


# --------------------------------------------------------------- cut planning
def plan_cuts(words: list[dict[str, Any]], clip_len: float, audio: dict[str, Any]) -> list[tuple[float, float]]:
    """Keep-ranges (clip-relative seconds). Conservative by design: only pauses longer than `silence_min`
    are shortened (never below `silence_keep`) and only known filler tokens are dropped."""
    remove: list[tuple[float, float]] = []
    if audio.get("remove_fillers"):
        for w in words:
            if cap_mod.is_filler(w["w"]):
                remove.append((max(0.0, w["s"] - 0.02), w["e"] + 0.05))
    if audio.get("remove_silence"):
        smin = max(0.6, float(audio.get("silence_min", 1.0)))
        keep = max(0.15, min(float(audio.get("silence_keep", 0.35)), smin))
        prev_end = 0.0
        for w in words:
            gap = w["s"] - prev_end
            if gap > smin:
                remove.append((prev_end + keep / 2, w["s"] - keep / 2))
            prev_end = max(prev_end, w["e"])
        tail = clip_len - prev_end
        if tail > smin:
            remove.append((prev_end + keep, clip_len))
    if not remove:
        return [(0.0, clip_len)]
    remove.sort()
    merged: list[list[float]] = []
    for a, b in remove:
        if merged and a <= merged[-1][1] + 0.01:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keep_r, t = [], 0.0
    for a, b in merged:
        if a - t > 0.15:
            keep_r.append((t, a))
        t = max(t, b)
    if clip_len - t > 0.15:
        keep_r.append((t, clip_len))
    return keep_r or [(0.0, clip_len)]


def remap_words(words: list[dict[str, Any]], keep: list[tuple[float, float]]) -> list[dict[str, Any]]:
    if len(keep) == 1 and keep[0][0] == 0.0:
        return words
    offsets, acc = [], 0.0
    for a, b in keep:
        offsets.append(acc - a)
        acc += b - a
    out = []
    for w in words:
        mid = (w["s"] + w["e"]) / 2
        for (a, b), off in zip(keep, offsets):
            if a <= mid <= b:
                out.append({**w, "s": max(w["s"], a) + off, "e": min(w["e"], b) + off})
                break
    return out


# ------------------------------------------------------------ filtergraph
def build_video_graph(*, src_w: int, src_h: int, ow: int, oh: int, layout: dict[str, Any], fa: face_mod.FaceAnalysis | None,
                      clip_len: float, out_fps: float | None, notes: list[str]) -> str:
    """Returns the filter chain text producing label [vl] (layout applied, output size, 1:1 SAR)."""
    mode = layout.get("mode", "auto")
    manual = layout.get("manual") or {}
    src_ar, out_ar = src_w / src_h, ow / oh
    faces_ok = fa is not None and fa.coverage >= 0.3 and bool(fa.tracks)

    if mode == "auto":
        if abs(src_ar - out_ar) / out_ar < 0.03:
            mode = "fill"  # same shape: plain scale
            notes.append("source already has the target aspect ratio")
        elif faces_ok:
            mode = "fill"
        elif src_ar > out_ar:
            mode = "blur"
            notes.append("no faces found: using blurred-background layout")
        else:
            mode = "fill"
    if mode == "fill" and not faces_ok and src_ar > out_ar * 1.25 and layout.get("manual", {}).get("center_x") is None \
            and layout.get("mode") == "auto":
        mode = "blur"

    fps_f = f"fps={out_fps:g}," if out_fps else ""
    zoom = float(layout.get("zoom", 0) or 0)

    if mode == "blur":
        sigma = max(2, float(layout.get("blur_strength", 28)) / 7)
        bw, bh = max(2, ow // 8 // 2 * 2), max(2, oh // 8 // 2 * 2)
        return (f"[0:v]{fps_f}split=2[bg][fg];"
                f"[bg]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},gblur=sigma={sigma:.1f},"
                f"eq=brightness=-0.06:saturation=1.1,scale={ow}:{oh}:flags=bilinear[b];"
                f"[fg]scale={ow}:{oh}:force_original_aspect_ratio=decrease:flags=lanczos[f];"
                f"[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1[vl]")

    if mode == "split":
        m = int(ow * 0.04)
        pw, ph = ow - 2 * m, (oh - 3 * m) // 2
        pw, ph = pw - pw % 2, ph - ph % 2
        pos = face_mod.two_person_positions(fa) if fa else None
        left, right = manual.get("left_x"), manual.get("right_x")
        ly = ry = 0.45
        fh = None
        if pos:
            (lx0, ly, fl), (rx0, ry, fr) = pos
            left = lx0 if left is None else left
            right = rx0 if right is None else right
            fh = max(fl, fr)
        else:
            if left is None or right is None:
                notes.append("could not find two people: using default positions (adjust left/right in the editor)")
            left = 0.3 if left is None else left
            right = 0.7 if right is None else right
        cw, ch, axis = crop_geometry(src_w, src_h, pw, ph)
        # Zoom in so each panel shows mostly its own person: window no wider than ~90% of the distance between them.
        dist_px = abs(right - left) * src_w
        if dist_px > 0:
            cw2 = int(min(cw, max(dist_px * 0.9, src_h * 0.35 * pw / ph)) // 2 * 2)
            ch2 = int(round(cw2 * ph / pw / 2) * 2)
            if ch2 <= src_h and cw2 >= 64:
                cw, ch = cw2, ch2

        def crop_at(cx: float, cy: float) -> str:
            x = max(0, min(src_w - cw, int(round((cx * src_w - cw / 2) / 2) * 2)))
            y = max(0, min(src_h - ch, int(round((cy * src_h - ch * 0.42) / 2) * 2)))
            return f"crop={cw}:{ch}:{x}:{y}"
        if layout.get("split_background", "blur") == "blur":
            bw, bh = max(2, ow // 8 // 2 * 2), max(2, oh // 8 // 2 * 2)
            bg = (f"[bgs]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},gblur=sigma=4,"
                  f"eq=brightness=-0.1,scale={ow}:{oh}:flags=bilinear[b]")
        else:
            bg = f"color=c=black:s={ow}x{oh}:r={out_fps or 30}[b]"
        head = f"[0:v]{fps_f}split=3[bgs][a][c];" if layout.get("split_background", "blur") == "blur" else f"[0:v]{fps_f}split=2[a][c];"
        return (f"{head}{bg};[a]{crop_at(left, ly)},scale={pw}:{ph}:flags=lanczos,setsar=1[top];"
                f"[c]{crop_at(right, ry)},scale={pw}:{ph}:flags=lanczos,setsar=1[bot];"
                f"[b][top]overlay={m}:{m}[t1];[t1][bot]overlay={m}:{m * 2 + ph},setsar=1[vl]")

    # fill: tracked / static crop
    cw, ch, axis = crop_geometry(src_w, src_h, ow, oh)
    frac = (cw / src_w) if axis == "x" else (ch / src_h)
    span_px = src_w - cw if axis == "x" else src_h - ch
    px = float(src_w if axis == "x" else src_h)
    mc = manual.get("center_x")
    if mc is not None:
        keys = [(0.0, float(mc))]
    elif layout.get("track", True) and faces_ok:
        series = face_mod.speaker_series(fa)
        keys = face_mod.camera_keyframes(series, clip_len, frac, idx=1 if axis == "x" else 2)
        if axis == "y":
            vc = face_mod.vertical_center(fa)
            keys = [(0.0, vc if vc is not None else 0.5)]
    else:
        keys = [(0.0, 0.5)]
    if axis == "x":
        expr = pwl_expr(keys, px, cw / 2, src_w - cw / 2)  # centre in px; converted to left edge below
        crop = f"crop={cw}:{ch}:x='({expr})-{cw / 2:.1f}':y={(src_h - ch) // 2}"
    else:
        expr = pwl_expr(keys, px, ch / 2, src_h - ch / 2)
        crop = f"crop={cw}:{ch}:x={(src_w - cw) // 2}:y='({expr})-{ch / 2:.1f}'"
    chain = f"[0:v]{fps_f}{crop},scale={ow}:{oh}:flags=lanczos,setsar=1"
    if zoom > 0:
        d = max(clip_len, 1.0)
        chain += f",scale=w='trunc({ow}*(1+{zoom:.3f}*min(t/{d:.2f},1))/2)*2':h=-2:eval=frame:flags=bilinear,crop={ow}:{oh}"
    return chain + "[vl]"


def select_expr(keep: list[tuple[float, float]]) -> str:
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)


def encode_args(enc: dict[str, Any], out_fps: float | None, has_audio: bool) -> list[str]:
    codec = enc.get("codec", "h264")
    crf = str(enc.get("crf", 20))
    preset = enc.get("preset", "veryfast")
    if codec == "h265":
        v = ["-c:v", "libx265", "-crf", crf, "-preset", preset, "-tag:v", "hvc1", "-x265-params", "log-level=error"]
    elif codec == "vp9":
        v = ["-c:v", "libvpx-vp9", "-crf", crf, "-b:v", "0", "-row-mt", "1", "-deadline", "good", "-cpu-used", "4"]
    else:
        v = ["-c:v", "libx264", "-crf", crf, "-preset", preset, "-profile:v", "high"]
    v += ["-pix_fmt", "yuv420p"]
    a = ["-c:a", "aac", "-b:a", enc.get("audio_bitrate", "192k"), "-ar", "48000"] if has_audio else ["-an"]
    return v + a + ["-movflags", "+faststart"]


LOGO_POSITIONS = {
    "top_left": ("{m}", "{m}"), "top_right": ("W-w-{m}", "{m}"),
    "bottom_left": ("{m}", "H-h-{m}"), "bottom_right": ("W-w-{m}", "H-h-{m}"), "center": ("(W-w)/2", "(H-h)/2"),
}


def _hex(c: str, default: str = "FFFFFF") -> str:
    c = (c or "").lstrip("#")
    return c.upper() if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c) else default


def video_overlays(vlabel: str, *, ow: int, oh: int, out_len: float, out_fps: float | None, branding: dict[str, Any],
                   logo_input: int | None) -> tuple[list[str], str]:
    """Filter parts adding the logo and the progress bar on top of `[vlabel]`. Returns (parts, final_label)."""
    parts: list[str] = []
    logo = (branding or {}).get("logo") or {}
    if logo.get("enabled") and logo_input is not None:
        pos = logo.get("position", "top_right")
        if pos not in LOGO_POSITIONS:
            raise ValueError(f"Unknown logo position '{pos}'. Use one of: {', '.join(LOGO_POSITIONS)}")
        m = int(round(ow * max(0.0, min(0.2, float(logo.get("margin", 0.04))))))
        x, y = (e.format(m=m) for e in LOGO_POSITIONS[pos])
        width = max(16, int(ow * max(0.03, min(0.6, float(logo.get("size", 0.16)))) // 2 * 2))
        op = max(0.05, min(1.0, float(logo.get("opacity", 0.9))))
        enable = f":enable='lt(t,{max(0.2, float(logo.get('seconds', 3.0))):g})'" if logo.get("show") == "first" else ""
        parts.append(f"[{logo_input}:v]scale={width}:-2,format=rgba,colorchannelmixer=aa={op:.2f}[lg]")
        parts.append(f"[{vlabel}][lg]overlay=x={x}:y={y}:shortest=1{enable}[vlogo]")
        vlabel = "vlogo"
    bar = (branding or {}).get("progress_bar") or {}
    if bar.get("enabled"):
        bh = max(2, int(round(ow * float(bar.get("height", 8)) / 1080)) // 2 * 2)
        op = max(0.1, min(1.0, float(bar.get("opacity", 0.95))))
        y = "0" if bar.get("position") == "top" else "H-h"
        r = out_fps or 30
        parts.append(f"color=c=0x{_hex(bar.get('color', '#FACC15'), 'FACC15')}@{op:.2f}:s={ow}x{bh}:r={r:g}:d={out_len + 1:.3f},format=rgba[bar]")
        parts.append(f"[{vlabel}][bar]overlay=x='-w+w*min(t/{max(out_len, 0.1):.3f},1)':y={y}:eval=frame:shortest=1[vbar]")
        vlabel = "vbar"
    return parts, vlabel


REF_LUFS = -16.0        # loudness the ducking detector is calibrated for
DUCK_L0_DB = -15.8      # detector level (dBFS) that speech at REF_LUFS produces (fitted from measurements, see tests)
DUCK_RATIO = 20.0


def duck_threshold(duck_db: float) -> float:
    """Sidechain threshold (linear) giving ≈ `duck_db` of music reduction while someone speaks.
    With a high ratio the reduction is ≈ (level − threshold)·(1 − 1/ratio), so threshold = level − depth/(1 − 1/ratio)."""
    depth = max(1.0, min(24.0, float(duck_db)))
    t_db = DUCK_L0_DB - depth / (1.0 - 1.0 / DUCK_RATIO)
    return float(max(0.000977, min(1.0, 10 ** (t_db / 20.0))))


def music_chain(*, music_input: int, out_len: float, music: dict[str, Any]) -> str:
    """Looped, loudness-matched, faded music bed → label [mu]."""
    fade_in = max(0.0, min(5.0, float(music.get("fade_in", 0.5))))
    fade_out = max(0.0, min(8.0, float(music.get("fade_out", 1.5))))
    rel = max(-40.0, min(0.0, float(music.get("level_db", -18.0))))
    chain = [f"[{music_input}:a]atrim=duration={out_len + 1:.3f}", "asetpts=PTS-STARTPTS", "aresample=48000",
             "aformat=sample_fmts=fltp:channel_layouts=stereo", "loudnorm=I=-16:TP=-1.5:LRA=11", "aresample=48000",
             f"volume={rel:.1f}dB"]
    if fade_in > 0:
        chain.append(f"afade=t=in:d={fade_in:.2f}")
    if fade_out > 0 and out_len > fade_out + 0.5:
        chain.append(f"afade=t=out:st={out_len - fade_out:.3f}:d={fade_out:.2f}")
    return ",".join(chain) + "[mu]"


def build_filter_script(*, video_graph: str, keep: list[tuple[float, float]], audio: dict[str, Any], has_audio: bool,
                        ass_name: str | None, out_fps: float | None, out_len: float = 0.0, ow: int = 1080, oh: int = 1920,
                        branding: dict[str, Any] | None = None, music: dict[str, Any] | None = None,
                        logo_input: int | None = None, music_input: int | None = None,
                        speech_lufs: float | None = None) -> tuple[str, list[str]]:
    """Complete -filter_complex_script text and the output map args."""
    cuts = not (len(keep) == 1 and keep[0][0] == 0.0)
    parts = [video_graph]
    vlabel = "vl"
    if cuts:
        r = out_fps or 30
        parts.append(f"[{vlabel}]select='{select_expr(keep)}',setpts=N/({r:g}*TB)[vc]")
        vlabel = "vc"
    if ass_name:
        parts.append(f"[{vlabel}]ass={ass_name}:fontsdir='{ff_path(FONTS_DIR)}'[vf]")
        vlabel = "vf"
    extra, vlabel = video_overlays(vlabel, ow=ow, oh=oh, out_len=out_len or sum(b - a for a, b in keep), out_fps=out_fps,
                                   branding=branding or {}, logo_input=logo_input)
    parts += extra
    maps = ["-map", f"[{vlabel}]"]

    use_music = bool(music and music.get("enabled") and music_input is not None)
    if has_audio:
        chain = ["[0:a]aresample=48000"]
        if audio.get("denoise"):
            chain.append("afftdn=nf=-28")
        if cuts:
            chain.append(f"aselect='{select_expr(keep)}',asetpts=N/SR/TB")
        if audio.get("normalize", True):
            chain.append(f"loudnorm=I={float(audio.get('target_lufs', -16)):g}:TP=-1.5:LRA=11,aresample=48000")
        if use_music:
            chain.append("aformat=sample_fmts=fltp:channel_layouts=stereo")
        parts.append(",".join(chain) + ("[sp]" if use_music else "[af]"))
    if use_music:
        total = out_len or sum(b - a for a, b in keep)
        parts.append(music_chain(music_input=music_input, out_len=total, music=music or {}))
        if has_audio:
            duck = float((music or {}).get("duck_db", 8.0))
            if (music or {}).get("duck", True) and duck > 0:
                # the detector hears a copy of the speech levelled to REF_LUFS, so the depth does not depend on how loud the source is
                if speech_lufs is None:
                    speech_lufs = float(audio.get("target_lufs", REF_LUFS)) if audio.get("normalize", True) else REF_LUFS
                gain = max(-30.0, min(30.0, REF_LUFS - speech_lufs))
                parts.append("[sp]asplit=2[sp1][sp2]")
                parts.append(f"[sp2]volume={gain:.2f}dB[sc]")
                parts.append(f"[mu][sc]sidechaincompress=threshold={duck_threshold(duck):.5f}:ratio={DUCK_RATIO:g}:attack=20:release=450:makeup=1[mud]")
                parts.append("[sp1][mud]amix=inputs=2:duration=first:normalize=0:dropout_transition=0,alimiter=limit=0.97[af]")
            else:
                parts.append("[sp][mu]amix=inputs=2:duration=first:normalize=0:dropout_transition=0,alimiter=limit=0.97[af]")
        else:
            parts.append("[mu]alimiter=limit=0.97[af]")
    if has_audio or use_music:
        maps += ["-map", "[af]"]
    return ";\n".join(parts), maps


def caption_words_for_clip(transcript_segments: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    out = []
    for seg in transcript_segments:
        if seg["end"] < start or seg["start"] > end:
            continue
        for w in seg.get("words", []):
            if w["s"] >= start - 0.05 and w["e"] <= end + 0.1:
                out.append({"w": w["w"], "s": round(w["s"], 3), "e": round(w["e"], 3)})
    return out


def prepare_words(words_abs: list[dict[str, Any]], start: float, clip_len: float, cap: dict[str, Any]) -> list[dict[str, Any]]:
    words = []
    for w in words_abs:
        s, e = w["s"] - start, w["e"] - start
        if e <= 0 or s >= clip_len:
            continue
        words.append({**w, "s": max(0.0, s), "e": min(clip_len, e)})
    if cap.get("keyword_emphasis"):
        pending = [w for w in words if "hl" not in w]
        if len(pending) == len(words):
            cap_mod.pick_keywords(words)
    return words


def render(ctx: JobContext, *, clip_id: int, source: Path, face_source: Path, start: float, end: float, settings: dict[str, Any],
           words_abs: list[dict[str, Any]], title_fallback: str, out_path: Path, src_info: dict[str, Any],
           logo_path: Path | None = None, music_path: Path | None = None) -> dict[str, Any]:
    st = resolve_settings(copy.deepcopy(settings))  # older clips lack newer keys: fill from defaults
    enc, audio, layout, cap, title = st["encode"], st["audio"], st["layout"], st["captions"], st["title"]
    ow, oh = media.output_size(st.get("aspect", "9:16"), int(enc.get("resolution", 1080)))
    clip_len = end - start
    if clip_len <= 0.3:
        raise media.MediaError("Clip is shorter than 0.3 seconds.")
    out_fps = float(enc["fps"]) if enc.get("fps") else None
    notes: list[str] = []

    fa = None
    needs_faces = layout.get("mode", "auto") in ("auto", "fill", "split") and not (
        layout.get("mode") == "fill" and (not layout.get("track", True) or layout.get("manual", {}).get("center_x") is not None))
    if needs_faces and src_info["width"] / src_info["height"] > (ow / oh) * 1.03 or layout.get("mode") == "split":
        ctx.progress(0.03, "Analysing faces", force=True)
        try:
            fa = face_mod.analyze(face_source, start, end, ctx=ctx, progress_base=0.03, progress_span=0.12)
            ctx.log(f"faces: detector={fa.detector} coverage={fa.coverage:.0%} tracks={len(fa.tracks)} samples={fa.samples}")
        except Exception as e:  # noqa: BLE001
            ctx.log(f"face analysis failed ({e}); using fallback layout")
            notes.append("face analysis failed")

    words = prepare_words(words_abs, start, clip_len, cap)
    keep = plan_cuts(words, clip_len, audio)
    out_len = sum(b - a for a, b in keep)
    if len(keep) > 1 or keep[0][0] != 0.0:
        ctx.log(f"cuts: {clip_len:.1f}s → {out_len:.1f}s ({len(keep)} kept ranges)")
    mwords = remap_words(words, keep)

    tmp = S.tmp_dir / f"render{ctx.job_id}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        title_text = (title.get("text") or title_fallback or "").strip()
        ass_name = None
        if (cap.get("enabled", True) and mwords) or (title.get("enabled") and title_text):
            (tmp / "subs.ass").write_text(cap_mod.build_ass(mwords, cap, title, title_text, ow, oh, out_len), encoding="utf-8")
            ass_name = "subs.ass"
        vg = build_video_graph(src_w=src_info["width"], src_h=src_info["height"], ow=ow, oh=oh, layout=layout, fa=fa,
                               clip_len=clip_len, out_fps=out_fps, notes=notes)
        branding, music = st.get("branding", {}), st.get("music", {})
        use_logo = bool(branding.get("logo", {}).get("enabled") and logo_path)
        use_music = bool(music.get("enabled") and music_path)
        inputs = ["-ss", f"{start:.3f}", "-t", f"{clip_len:.3f}", "-i", str(source)]
        nxt, logo_idx, music_idx = 1, None, None
        if use_logo:
            inputs += ["-loop", "1", "-framerate", f"{out_fps or 30:g}", "-i", str(logo_path)]
            logo_idx, nxt = nxt, nxt + 1
        if use_music:
            inputs += ["-stream_loop", "-1", "-i", str(music_path)]
            music_idx, nxt = nxt, nxt + 1
        has_out_audio = bool(src_info["has_audio"] or use_music)
        speech_lufs = None
        if use_music and src_info["has_audio"] and music.get("duck", True) and not audio.get("normalize", True):
            from .. import qc as qc_mod  # local import: avoids a cycle at module load
            speech_lufs = qc_mod.measure_lufs(source, start, clip_len)
            ctx.log(f"speech loudness for ducking: {speech_lufs if speech_lufs is not None else 'not measurable'} LUFS")
        script, maps = build_filter_script(video_graph=vg, keep=keep, audio=audio, has_audio=src_info["has_audio"],
                                           ass_name=ass_name, out_fps=out_fps, out_len=out_len, ow=ow, oh=oh,
                                           branding=branding if use_logo or branding.get("progress_bar", {}).get("enabled") else {},
                                           music=music if use_music else None, logo_input=logo_idx, music_input=music_idx,
                                           speech_lufs=speech_lufs)
        (tmp / "graph.txt").write_text(script, encoding="utf-8")
        tmp_out = out_path.with_suffix(".tmp.mp4")
        args = [*inputs, *media.filter_complex_file_args("graph.txt"),
                *maps, *encode_args(enc, out_fps, has_out_audio), "-t", f"{out_len:.3f}", str(tmp_out)]
        try:
            media.run_ffmpeg(args, ctx=ctx, duration=out_len, progress_base=0.16, progress_span=0.8, label="Rendering", cwd=tmp)
            tmp_out.replace(out_path)
        finally:
            tmp_out.unlink(missing_ok=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for n in notes:
        ctx.log("note: " + n)
    return {"notes": notes, "out_len": out_len, "w": ow, "h": oh, "has_audio": bool(src_info["has_audio"] or (music.get("enabled") and music_path))}
