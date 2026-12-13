"""Shapes drawn with Pillow in brand colours only: UI overlay cards, the animated end-card background and the
thumbnail backdrop. Text is never drawn here (libass draws all text, see ``ass.py``).

The end card moves for real: drifting particles and a slow glow, frame by frame (no still image, no zoom).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from pipeline import ff
from pipeline.brand import Brand


@dataclass(frozen=True)
class CardLayout:
    """Where a UI card sits on the 1080x1920 frame and where its text lines go (centre points)."""

    box: tuple[int, int, int, int]
    lines: list[tuple[int, int]]
    button: tuple[int, int, int, int] | None


POSITIONS = {"upper": 520, "center": 900, "lower": 1180}


def overlay_card(brand: Brand, overlay: dict[str, Any], dest: Path) -> CardLayout:
    """A rounded UI card (phone/laptop/terminal/timer/text/meter) as a transparent 1080x1920 PNG."""
    kind = str(overlay.get("kind", "text_card"))
    lines = [str(x) for x in overlay.get("lines", [])][:6] or [""]
    width = 760 if kind in ("phone_ui", "timer", "meter", "text_card") else 900
    row = 78
    height = 120 + row * len(lines) + (120 if kind == "phone_ui" else 0)
    cy = POSITIONS.get(str(overlay.get("position", "center")), 900)
    x0, y0 = (1080 - width) // 2, cy - height // 2
    box = (x0, y0, x0 + width, y0 + height)
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    dark = kind == "terminal"
    fill = brand.rgb("bg_dark") if dark else brand.rgb("cream")
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (box[0] + 10, box[1] + 18, box[2] + 10, box[3] + 18), 40, fill=(*brand.rgb("edge"), 150)
    )
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    draw.rounded_rectangle(box, 40, fill=(*fill, 246), outline=(*brand.rgb("glow"), 255), width=3)
    draw.rounded_rectangle((box[0], box[1], box[2], box[1] + 70), 40, fill=(*brand.rgb("box"), 255))
    draw.rectangle((box[0], box[1] + 40, box[2], box[1] + 70), fill=(*brand.rgb("box"), 255))
    for i in range(3):
        draw.ellipse(
            (box[0] + 30 + i * 34, box[1] + 25, box[0] + 50 + i * 34, box[1] + 45), fill=(*brand.rgb("glow"), 255)
        )
    centres = [(1080 // 2, box[1] + 120 + row * i) for i in range(len(lines))]
    button = None
    if kind == "phone_ui":
        bw, bh = width - 140, 86
        bx, by = (1080 - bw) // 2, box[3] - 120
        button = (bx, by, bx + bw, by + bh)
        draw.rounded_rectangle(button, 43, fill=(*brand.rgb("accent"), 255))
    if kind == "meter":
        draw.rounded_rectangle(
            (box[0] + 60, box[3] - 60, box[2] - 60, box[3] - 36), 12, fill=(*brand.rgb("muted"), 255)
        )
        frac = float(overlay.get("fraction", 0.4))
        draw.rounded_rectangle(
            (box[0] + 60, box[3] - 60, box[0] + 60 + int((width - 120) * max(0.0, min(1.0, frac))), box[3] - 36),
            12,
            fill=(*brand.rgb("accent"), 255),
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest)
    return CardLayout(box, centres, button)


def endcard_frames(brand: Brand, folder: Path, seconds: float, fps: int, size: tuple[int, int], seed: int = 7) -> Path:
    """Animated end-card background: deep green, a breathing glow that drifts, a soft light sweep and rising
    particles. Every frame differs over a large area, so it passes freezedetect and the frame-difference check
    at any output size (measured: tests/test_graphics.py). Returns an mp4."""
    folder.mkdir(parents=True, exist_ok=True)
    w, h = size
    unit = w / 1080
    rng = random.Random(seed)
    particles = [
        (rng.random() * w, rng.random() * h, 0.6 + rng.random() * 1.4, rng.random() * math.tau, 3 + rng.random() * 5)
        for _ in range(120)
    ]
    bg = brand.rgb("bg_dark")
    dot = brand.rgb("particles")
    glow = Image.new("RGB", size, brand.rgb("pale_glow"))
    base = Image.new("RGB", size, bg)
    base.paste(Image.new("RGB", size, brand.rgb("edge")), (0, 0), _vignette(size))
    sw, sh = max(16, w // 4), max(16, h // 4)
    count = max(2, round(seconds * fps))
    for i in range(count):
        t = i / fps
        mask = Image.new("L", (sw, sh), 0)
        d = ImageDraw.Draw(mask)
        radius = min(sw, sh) * (0.30 + 0.12 * math.sin(t * 2.8))
        cx = sw / 2 + math.sin(t * 1.3) * sw * 0.10
        cy = sh * 0.45 + math.cos(t * 1.1) * sh * 0.05
        d.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=int(58 + 22 * math.sin(t * 2.8)))
        band = ((t * 0.6) % 1.8 - 0.4) * sw  # a broad diagonal light sweep crossing the card
        d.polygon(
            [(band, 0), (band + sw * 0.22, 0), (band + sw * 0.22 - sh * 0.35, sh), (band - sh * 0.35, sh)], fill=26
        )
        mask = mask.filter(ImageFilter.GaussianBlur(max(2, sw // 10))).resize(size, Image.Resampling.BILINEAR)
        img = Image.composite(glow, base, mask)
        d = ImageDraw.Draw(img)
        for x, y, speed, phase, r in particles:
            px = (x + math.sin(phase + t * 1.4) * 26 * speed * unit) % w
            py = (y - t * 110 * speed * unit) % h
            rr = max(1.0, r * unit)
            d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=dot)
        img.save(folder / f"e{i:05d}.png")
    out = folder / "endcard.mp4"
    ff.run(
        [
            "-framerate",
            str(fps),
            "-i",
            folder / "e%05d.png",
            "-c:v",
            "libx264",
            "-crf",
            "12",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            out,
        ]
    )
    return out


def _vignette(size: tuple[int, int]) -> Image.Image:
    w, h = size
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((-w * 0.25, -h * 0.15, w * 1.25, h * 1.15), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(max(4, w // 8)))
    return Image.eval(mask, lambda v: 255 - v)


def thumbnail_base(brand: Brand, source: Path, dest: Path) -> Path:
    """A real generated frame, covered to 1080x1920, warmed slightly, with a deep-green gradient for the title."""
    img = Image.open(source).convert("RGB")
    scale = max(1080 / img.width, 1920 / img.height)
    img = img.resize((int(img.width * scale + 0.5), int(img.height * scale + 0.5)), Image.Resampling.LANCZOS)
    left, top = (img.width - 1080) // 2, (img.height - 1920) // 2
    img = img.crop((left, top, left + 1080, top + 1920))
    grad = Image.new("L", (1, 1920))
    for y in range(1920):
        grad.putpixel((0, y), int(235 * max(0.0, (y - 1000) / 920) ** 1.4))
    grad = grad.resize((1080, 1920))
    shade = Image.new("RGB", (1080, 1920), brand.rgb("edge"))
    img.paste(shade, (0, 0), grad)
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest)
    return dest
