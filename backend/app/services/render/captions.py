"""ASS subtitle generation: word-synchronised captions, keyword emphasis, word-by-word animation, title overlay."""
from __future__ import annotations

import re
from typing import Any

FONT_WEIGHTS = {  # key -> (ass fontname suffix, bold flag)
    "regular": ("", 0), "semibold": (" SemiBold", 0), "bold": ("", 1), "extrabold": (" ExtraBold", 0), "black": (" Black", 0),
}

STOP = set("""a an and are as at be but by for from has have he her his i if in is it its me my not of on or our she so that the their them
then there they this to was we were what when which who will with you your și si sau dar că ca cu de din în in la mai nu o pe pentru să sa se
un una unei unui este sunt am ai are ați ati au fi fost ce cum când cand unde care iar însă insa deci foarte doar așa asa dacă daca""".split())

FILLERS = {"um", "uh", "uhm", "umm", "er", "erm", "hmm", "hm", "mm", "mmm", "ă", "ăă", "ăăă", "ăăăă", "eee", "ee", "eeee", "aaa", "îăă", "ămm", "ăm"}


def hex_to_ass(hex_color: str, alpha: int = 0) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _c(hex_color: str) -> str:  # inline override form &HBBGGRR&
    h = hex_color.lstrip("#")
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def esc(t: str) -> str:
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, r = divmod(cs, 360000)
    m, r = divmod(r, 6000)
    s, c = divmod(r, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def norm_token(w: str) -> str:
    return re.sub(r"[^\wăâîșțşţ]", "", w.lower())


def is_filler(w: str) -> bool:
    return norm_token(w) in FILLERS


def pick_keywords(words: list[dict[str, Any]], per: int = 4) -> None:
    """Mark `hl` on the most meaningful word of each ~`per` word group (heuristic; user can edit)."""
    for i in range(0, len(words), per):
        grp = words[i:i + per]
        best, score = None, 0
        for w in grp:
            tok = norm_token(w["w"])
            sc = (4 if re.search(r"\d", tok) else 0) + (len(tok) if tok not in STOP else 0) + (2 if w["w"].rstrip().endswith(("!", "?")) else 0)
            if sc > score and len(tok) >= 4 or (sc > score and re.search(r"\d", tok)):
                best, score = w, sc
        if best is not None:
            best["hl"] = True


def _chunks(words: list[dict[str, Any]], max_words: int, max_chars: int) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for w in words:
        if cur:
            gap = w["s"] - cur[-1]["e"]
            chars = sum(len(x["w"]) + 1 for x in cur) + len(w["w"])
            if len(cur) >= max_words or gap > 0.7 or chars > max_chars or cur[-1]["w"].rstrip().endswith((".", "?", "!", "…")):
                out.append(cur)
                cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def _wrap_two_lines(tokens: list[str], max_chars: int) -> str:
    text = " ".join(tokens)
    if len(text) <= max_chars or len(tokens) < 2:
        return text
    best, bd = 1, 10**9
    for i in range(1, len(tokens)):
        d = abs(len(" ".join(tokens[:i])) - len(" ".join(tokens[i:])))
        if d < bd:
            best, bd = i, d
    return " ".join(tokens[:best]) + "\\N" + " ".join(tokens[best:])


def build_ass(words: list[dict[str, Any]], cap: dict[str, Any], title: dict[str, Any] | None, title_text: str,
              out_w: int, out_h: int, clip_len: float) -> str:
    k = out_w / 1080.0
    fontname, bold = FONT_WEIGHTS.get(cap.get("weight", "bold"), ("", 1))
    family = f"{cap.get('font', 'Inter')}{fontname}"
    size = max(10, int(cap.get("size", 60) * k))
    outline = float(cap.get("outline_width", 4)) * k
    box = bool(cap.get("box"))
    box_alpha = int((1 - float(cap.get("box_opacity", 0.55))) * 255)
    primary = hex_to_ass(cap.get("primary_color", "#FFFFFF"))
    hl_color = cap.get("highlight_color", "#FACC15")
    if box:
        outline_col = hex_to_ass("#000000", box_alpha)
        border_style, outline_v, shadow_v = 3, max(8.0, size * 0.22), 0
    else:
        outline_col = hex_to_ass(cap.get("outline_color", "#000000"))
        border_style, outline_v, shadow_v = 1, outline, float(cap.get("shadow", 0)) * k
    tsize = max(10, int(((title or {}).get("size", 56)) * k))
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {out_w}", f"PlayResY: {out_h}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{family},{size},{primary},{primary},{outline_col},&H80000000,{bold},0,0,0,100,100,0,0,{border_style},{outline_v:.1f},{shadow_v:.1f},5,40,40,40,1",
        f"Style: Title,{family},{tsize},{hex_to_ass((title or {}).get('color', '#FFFFFF'))},&H00FFFFFF,{hex_to_ass('#000000', 90 if (title or {}).get('box', True) else 0)},&H80000000,"
        f"{1},0,0,0,100,100,0,0,{3 if (title or {}).get('box', True) else 1},{max(10.0, tsize * 0.28):.1f},0,5,60,60,60,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    ev: list[str] = []
    cx, cy = out_w // 2, int(float(cap.get("position_y", 0.74)) * out_h)

    if cap.get("enabled", True) and words:
        upper = bool(cap.get("uppercase"))
        max_chars = max(10, int((out_w * 0.84) / (size * 0.56)) * int(cap.get("max_lines", 2)))
        line_chars = max(8, int((out_w * 0.84) / (size * 0.56)))
        anim = cap.get("animation", "none")
        emph = bool(cap.get("keyword_emphasis"))
        chunks = _chunks(words, int(cap.get("max_words", 5)), max_chars)
        for ci, ch in enumerate(chunks):
            c_start = ch[0]["s"]
            nxt = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else None
            c_end = min(ch[-1]["e"] + 0.35, nxt) if nxt is not None else ch[-1]["e"] + 0.35
            c_end = min(c_end, clip_len)
            if c_end <= c_start:
                continue

            def render(tokens: list[str], active: int | None) -> str:
                marked = []
                for idx, w in enumerate(ch):
                    tok = esc(tokens[idx].upper() if upper else tokens[idx])
                    if active is not None and idx == active:
                        tok = f"{{\\c{_c(hl_color)}\\t(0,90,\\fscx118\\fscy118)\\t(90,200,\\fscx106\\fscy106)}}{tok}{{\\r}}"
                    elif emph and w.get("hl") and anim != "word":
                        tok = f"{{\\c{_c(hl_color)}}}{tok}{{\\c{_c(cap.get('primary_color', '#FFFFFF'))}}}"
                    elif w.get("hl") and anim != "word" and not emph:
                        tok = f"{{\\c{_c(hl_color)}}}{tok}{{\\c{_c(cap.get('primary_color', '#FFFFFF'))}}}"
                    marked.append(tok)
                # wrap to at most two lines on word boundaries (plain length, ignoring override tags)
                plain = [re.sub(r"\{[^}]*\}", "", m) for m in marked]
                if len(" ".join(plain)) > line_chars and len(marked) > 1 and int(cap.get("max_lines", 2)) > 1:
                    best, bd = 1, 10**9
                    for i in range(1, len(marked)):
                        d = abs(len(" ".join(plain[:i])) - len(" ".join(plain[i:])))
                        if d < bd:
                            best, bd = i, d
                    return " ".join(marked[:best]) + "\\N" + " ".join(marked[best:])
                return " ".join(marked)

            tokens = [w["w"] for w in ch]
            pos = f"{{\\an5\\pos({cx},{cy})}}"
            if anim == "word":
                for wi, w in enumerate(ch):
                    ws = w["s"] if wi > 0 else c_start
                    we = ch[wi + 1]["s"] if wi + 1 < len(ch) else c_end
                    if we <= ws:
                        continue
                    ev.append(f"Dialogue: 0,{ass_time(ws)},{ass_time(we)},Cap,,0,0,0,,{pos}{render(tokens, wi)}")
            else:
                pop = "{\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)}" if anim == "pop" else ""
                ev.append(f"Dialogue: 0,{ass_time(c_start)},{ass_time(c_end)},Cap,,0,0,0,,{pos}{pop}{render(tokens, None)}")

    if title and title.get("enabled") and title_text.strip():
        tchars = max(10, int((out_w * 0.8) / (tsize * 0.56)))
        toks = esc(title_text.strip()).split()
        wrapped, line = [], ""
        for tk in toks:
            if line and len(line) + 1 + len(tk) > tchars:
                wrapped.append(line)
                line = tk
            else:
                line = f"{line} {tk}".strip()
        wrapped.append(line)
        ty = int(float(title.get("position_y", 0.14)) * out_h)
        dur = min(float(title.get("duration", 3.0)), clip_len)
        ev.append(f"Dialogue: 1,{ass_time(0)},{ass_time(dur)},Title,,0,0,0,,{{\\an5\\pos({cx},{ty})\\fad(220,220)}}{'\\N'.join(wrapped[:3])}")
    return "\n".join(lines + ev) + "\n"
