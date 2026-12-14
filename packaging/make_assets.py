#!/usr/bin/env python3
"""Generates the app icon (.ico/.png) and the installer wizard images from code, so the repo has no opaque binary art.
Run:  python packaging/make_assets.py"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "desktop" / "assets"
INNO = ROOT / "packaging" / "inno"
S = 1024  # draw large, then downsample


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def icon(size: int = S) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # vertical gradient, rounded square
    grad = Image.new("RGBA", (size, size))
    gd = ImageDraw.Draw(grad)
    for y in range(size):
        gd.line([(0, y), (size, y)], fill=lerp((52, 211, 153), (4, 120, 87), y / size) + (255,))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    # a vertical clip frame (9:16) with a play triangle — "short clip"
    fw, fh = int(size * 0.36), int(size * 0.64)
    x0, y0 = (size - fw) // 2, (size - fh) // 2
    d.rounded_rectangle([x0, y0, x0 + fw, y0 + fh], radius=int(size * 0.05), outline=(4, 17, 11, 255), width=int(size * 0.045))
    cx, cy, r = size // 2, size // 2, int(size * 0.09)
    d.polygon([(cx - r * 0.7, cy - r), (cx - r * 0.7, cy + r), (cx + r * 1.1, cy)], fill=(4, 17, 11, 255))
    # a cut mark: two short diagonal strokes on the lower right
    w = int(size * 0.035)
    d.line([(x0 + fw - int(size * 0.02), y0 + fh + int(size * 0.02)), (x0 + fw + int(size * 0.10), y0 + fh - int(size * 0.08))], fill=(4, 17, 11, 255), width=w)
    return img


def wizard(w: int, h: int, small: bool) -> Image.Image:
    img = Image.new("RGB", (w, h), (11, 11, 13))
    d = ImageDraw.Draw(img)
    for y in range(h):
        d.line([(0, y), (w, y)], fill=lerp((11, 11, 13), (6, 40, 29), y / h))
    ic = icon(512).resize((int(w * (0.8 if not small else 0.9)),) * 2, Image.LANCZOS)
    img.paste(ic, ((w - ic.width) // 2, int(h * (0.12 if not small else 0.06))), ic)
    if not small:
        try:
            font = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Bold.otf", 22)
        except OSError:
            font = ImageFont.load_default()
        d.text((w // 2, int(h * 0.55)), "Clip Factory", fill=(236, 236, 241), font=font, anchor="mm")
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    INNO.mkdir(parents=True, exist_ok=True)
    big = icon()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "icon.png")
    big.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    wizard(164, 314, False).save(INNO / "wizard.bmp")
    wizard(55, 58, True).save(INNO / "wizard-small.bmp")
    print("wrote", OUT / "icon.ico", OUT / "icon.png", INNO / "wizard.bmp", INNO / "wizard-small.bmp")


if __name__ == "__main__":
    main()
