#!/usr/bin/env python3
"""Build the WearLoop demo video from real screenshots of the app + narration.

Each segment is one real screenshot (or a generated title/outro card) slowly
pushed in while the narration for that segment plays. Screenshots come from
tools/shots.py against the live run in data/.

    python3 tools/build_video.py
"""
from __future__ import annotations

import pathlib
import subprocess

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
FPS = 30

PAPER = (246, 241, 233)
INK = (18, 16, 14)
MUTED = (125, 116, 104)
ACCENT = (47, 111, 94)
CARD_BG = (20, 24, 22)
CREAM = (246, 241, 233)
LINE = (226, 217, 205)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHOTS = ROOT / "screenshots"
MEDIA = ROOT / "media"
OUT = MEDIA / "clips"

SANS_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

CAPTION_H = 96


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def title_card() -> Image.Image:
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 22, H], fill=ACCENT)
    # a little wardrobe-mark: circle with a needle-like stroke
    d.ellipse([130, 150, 262, 282], outline=ACCENT, width=8)
    d.line([(196, 150), (196, 282)], fill=ACCENT, width=5)
    d.ellipse([180, 200, 212, 232], fill=ACCENT)

    d.text((130, 340), "WearLoop", font=font(SANS_BOLD, 168), fill=INK)
    d.text((136, 560), "Try on what you already own —", font=font(SANS_BOLD, 58), fill=ACCENT)
    d.text((136, 634), "before you buy one more.", font=font(SANS_BOLD, 58), fill=ACCENT)
    d.line([(136, 742), (1180, 742)], fill=LINE, width=3)
    d.text((136, 770), "Clothsy AI try-on API  ·  cost per wear  ·  wardrobe overlap", font=font(SANS, 34), fill=MUTED)
    d.text((136, H - 92), "HackTheFashion Global'26  ·  Styling & Wardrobe  ·  KIM JUNGHYUN (@kim006z)", font=font(SANS, 28), fill=MUTED)
    return img


def outro_card() -> Image.Image:
    img = Image.new("RGB", (W, H), CARD_BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 18, H], fill=ACCENT)
    d.text((130, 140), "WearLoop", font=font(SANS_BOLD, 120), fill=CREAM)
    d.text((130, 300), "github.com/kim006z/wearloop", font=font(SANS_BOLD, 62), fill=(140, 210, 186))
    d.text((130, 420), "155 tests  ·  GitHub Actions CI green  ·  MIT licence", font=font(SANS, 40), fill=(170, 190, 180))
    d.text((130, 486), "Flask + Python  ·  Clothsy AI try-on API  ·  Playwright screenshots", font=font(SANS, 40), fill=(170, 190, 180))
    d.text((130, 590), "POST /images → POST /tryons (Idempotency-Key, 202) → GET /tryons/{id} polling → resultUrl", font=font(SANS, 32), fill=(170, 190, 180))
    d.text((130, 640), "AI labels kept in the file · photo ids auto-refreshed · retries honour Retry-After", font=font(SANS, 32), fill=(170, 190, 180))
    d.line([(130, 730), (1720, 730)], fill=(50, 70, 62), width=2)
    d.text((130, 780), "Try on what you already own — before you buy one more.", font=font(SANS_BOLD, 56), fill=CREAM)
    return img


def shot_frame(path: pathlib.Path, caption: str) -> Image.Image:
    shot = Image.open(path).convert("RGB")
    target_h = H - CAPTION_H
    scale = min(W / shot.width, target_h / shot.height)
    shot = shot.resize((round(shot.width * scale), round(shot.height * scale)), Image.LANCZOS)

    canvas = Image.new("RGB", (W, H), CARD_BG)
    x = (W - shot.width) // 2
    y = (target_h - shot.height) // 2
    canvas.paste(shot, (x, y))
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, target_h, W, H], fill=CARD_BG)
    d.rectangle([0, target_h, W, target_h + 4], fill=ACCENT)
    d.text((54, target_h + 26), caption, font=font(SANS_BOLD, 32), fill=CREAM)
    return canvas


def audio_seconds(path: pathlib.Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def render_segment(index: int, image: Image.Image, audio: pathlib.Path, pad: float) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    still = OUT / f"segment-{index}.png"
    image.save(still)
    duration = audio_seconds(audio) + pad
    clip = OUT / f"segment-{index}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(still), "-i", str(audio),
            "-t", f"{duration:.2f}",
            "-vf", "scale=2112:1188,zoompan=z='min(1+0.00014*on,1.05)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=30",
            "-af", f"adelay=280|280,apad=pad_dur={pad:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-shortest", str(clip),
        ],
        check=True, capture_output=True,
    )
    print(f"segment {index}: {duration:.1f}s  {audio.name}")
    return clip


def main() -> None:
    clips = []
    clips.append(render_segment(1, title_card(), MEDIA / "vo1.mp3", 1.2))
    clips.append(render_segment(
        2,
        shot_frame(SHOTS / "01-overview.png",
                   "One photo, the pieces you already own — cost per wear live for every piece"),
        MEDIA / "vo2.mp3", 0.7,
    ))
    clips.append(render_segment(
        3,
        shot_frame(SHOTS / "03-looks.png",
                   "Try on → POST /tryons returns a job id → poll GET /tryons/{id} every 2.5 s, with the elapsed timer on the card"),
        MEDIA / "vo3.mp3", 0.7,
    ))
    clips.append(render_segment(
        4,
        shot_frame(SHOTS / "05-look-approved.png",
                   "The real Clothsy render lands after 10m 37s — AI try-on badge, job trace, and an Approve step"),
        MEDIA / "vo4.mp3", 0.7,
    ))
    clips.append(render_segment(
        5,
        shot_frame(SHOTS / "03-looks.png",
                   "Errors are data: a rate-limited look shows the API's own message and a Try again button"),
        MEDIA / "vo5.mp3", 0.7,
    ))
    clips.append(render_segment(
        6,
        shot_frame(SHOTS / "06-buy-check.png",
                   "Before you buy: 4 overlaps, closest at 100% — your wardrobe already covers this; 43 wears to break even"),
        MEDIA / "vo6.mp3", 0.7,
    ))
    clips.append(render_segment(7, outro_card(), MEDIA / "vo7.mp3", 2.0))

    listing = OUT / "clips.txt"
    listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips))
    final = MEDIA / "wearloop-demo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(final)],
        check=True, capture_output=True,
    )
    print("wrote", final, f"{audio_seconds(final):.1f}s")


if __name__ == "__main__":
    main()
