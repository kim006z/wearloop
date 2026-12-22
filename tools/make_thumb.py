#!/usr/bin/env python3
"""Build the 1350x900 (3:2) Devpost thumbnail from the real live demo run.

    python3 tools/make_thumb.py [--look data/media/look_<id>.jpg] [--out docs/thumbnail.png]
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1350, 900
PAPER = (246, 241, 233)
INK = (18, 16, 14)
MUTED = (125, 116, 104)
ACCENT = (47, 111, 94)
LINE = (226, 217, 205)

SANS_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    scale = max(w / img.width, h / img.height)
    resized = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left = (resized.width - w) // 2
    top = (resized.height - h) // 2
    return resized.crop((left, top, left + w, top + h))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--look", default="")
    parser.add_argument("--out", default=os.path.join(ROOT, "docs", "thumbnail.png"))
    args = parser.parse_args()

    look_path = args.look
    if not look_path:
        candidates = sorted(glob.glob(os.path.join(ROOT, "data", "media", "look_*.jpg")))
        if not candidates:
            print("no look images in data/media", file=sys.stderr)
            return 1
        # prefer the red cardigan look when it is there
        look_path = candidates[0]
        for c in candidates:
            if "look_bccf83691713" in c:
                look_path = c

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    canvas = Image.new("RGB", (W, H), PAPER)

    # left: the real try-on render
    look = Image.open(look_path).convert("RGB")
    panel_w = 800
    left = fit_cover(look.crop((0, 200, look.width, 200 + round(look.width * H / panel_w))), panel_w, H)
    canvas.paste(left, (0, 0))

    d = ImageDraw.Draw(canvas)
    # AI label on the render
    d.rounded_rectangle([24, 24, 172, 60], radius=18, fill=(18, 16, 14))
    d.text((42, 33), "AI TRY-ON", font=font(SANS_BOLD, 20), fill=(255, 255, 255))

    # right panel
    x = panel_w + 44
    d.text((x, 74), "HackTheFashion Global'26  ·  Styling & Wardrobe", font=font(SANS, 20), fill=MUTED)
    d.text((x - 4, 108), "WearLoop", font=font(SANS_BOLD, 92), fill=INK)
    d.text((x, 232), "Try on what you already own —", font=font(SANS_BOLD, 31), fill=ACCENT)
    d.text((x, 272), "before you buy one more.", font=font(SANS_BOLD, 31), fill=ACCENT)

    d.line([(x, 336), (W - 40, 336)], fill=LINE, width=2)

    rows = [
        ("Clothsy AI try-on API", "your photo, your pieces"),
        ("Cost per wear", "₩ per wear, live for every piece"),
        ("Before you buy", "does it duplicate your wardrobe?"),
    ]
    y = 372
    for head, sub in rows:
        d.ellipse([x, y + 12, x + 12, y + 24], fill=ACCENT)
        d.text((x + 28, y), head, font=font(SANS_BOLD, 30), fill=INK)
        d.text((x + 28, y + 36), sub, font=font(SANS, 21), fill=MUTED)
        y += 104

    # before -> after strip
    before_path = os.path.join(ROOT, "demo_assets", "person_woman_8788797.jpg")
    if os.path.exists(before_path):
        before = Image.open(before_path).convert("RGB")
        before.thumbnail((150, 225))
        by = H - 250
        canvas.paste(before.resize((120, 180)), (x, by))
        d.text((x + 140, by + 70), "→", font=font(SANS_BOLD, 46), fill=ACCENT)
        after = look.copy()
        after.thumbnail((150, 225))
        canvas.paste(after.resize((120, 180)), (x + 200, by))
        d.text((x + 340, by + 60), "real Clothsy\nAPI render", font=font(SANS, 20), fill=MUTED)

    d.text((x, H - 40), "github.com/kim006z/wearloop · MIT licence", font=font(SANS, 18), fill=MUTED)

    canvas.save(args.out, "PNG", optimize=True)
    print("wrote", args.out, canvas.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
