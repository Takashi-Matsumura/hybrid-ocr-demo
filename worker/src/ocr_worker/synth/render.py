"""Render documents to images and apply graded degradations, tracking GT bboxes.

Degradation kinds and levels (level 0 = clean). Parameters are deterministic per
level; randomness (stamp position, noise) comes from the seeded RNG.
"""

from __future__ import annotations

import io
import math
import random
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .content import Document

FONTS = {
    "gothic": "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "gothic_bold": "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "mincho": "/System/Library/Fonts/ヒラギノ明朝 ProN.ttc",
}

PAGE_W = 1654  # A4 width @ 200 dpi
MARGIN = 110

# kind -> level -> params
LEVELS: dict[str, dict[int, dict]] = {
    "lowres": {1: {"scale": 0.6}, 2: {"scale": 0.45}, 3: {"scale": 0.33}},
    "blur": {1: {"radius": 1.0}, 2: {"radius": 1.8}, 3: {"radius": 2.6}},
    "skew": {1: {"deg": 1.0}, 2: {"deg": 2.5}, 3: {"deg": 5.0}},
    "jpeg": {1: {"quality": 40}, 2: {"quality": 20}, 3: {"quality": 8}},
    "noise": {1: {"sigma": 12}, 2: {"sigma": 25}, 3: {"sigma": 40}},
    "stamp": {
        1: {"n": 1, "alpha": 110},
        2: {"n": 2, "alpha": 160},
        3: {"n": 3, "alpha": 210},
    },
    "mixed": {
        1: {
            "scale": 0.7,
            "radius": 0.6,
            "deg": 0.8,
            "quality": 50,
            "sigma": 8,
            "n": 1,
            "alpha": 100,
        },
        2: {
            "scale": 0.55,
            "radius": 1.0,
            "deg": 1.5,
            "quality": 30,
            "sigma": 15,
            "n": 1,
            "alpha": 150,
        },
        3: {
            "scale": 0.42,
            "radius": 1.4,
            "deg": 2.5,
            "quality": 18,
            "sigma": 22,
            "n": 2,
            "alpha": 190,
        },
    },
}


@dataclass
class GTLine:
    text: str
    bbox: tuple[float, float, float, float]
    fields: dict[str, str]


def render(doc: Document, r: random.Random) -> tuple[Image.Image, list[GTLine]]:
    family = (
        "mincho" if doc.doc_type == "drawing_notes" and r.random() < 0.5 else "gothic"
    )
    y = MARGIN
    placed = []
    for ln in doc.lines:
        path = FONTS["gothic_bold"] if ln.bold and family == "gothic" else FONTS[family]
        font = ImageFont.truetype(path, ln.size)
        placed.append((ln, font, y))
        y += int(ln.size * 1.9)
    H = y + MARGIN
    img = Image.new("RGB", (PAGE_W, H), "white")
    d = ImageDraw.Draw(img)
    gts = []
    for ln, font, yy in placed:
        x = MARGIN + ln.indent
        d.text((x, yy), ln.text, font=font, fill=(20, 20, 20))
        gts.append(
            GTLine(
                ln.text,
                tuple(map(float, d.textbbox((x, yy), ln.text, font=font))),
                ln.fields,
            )
        )
    return img, gts


def _stamp(
    img: Image.Image, gts: list[GTLine], n: int, alpha: int, r: random.Random
) -> None:
    """Red seal overlapping value-bearing lines (amounts first): the realistic hard case."""
    targets = [g for g in gts if g.fields] or gts
    prio = [
        g for g in targets if any(k in g.fields for k in ("total", "subtotal", "tax"))
    ]
    chosen = (prio + [g for g in targets if g not in prio])[:n]
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    font = ImageFont.truetype(FONTS["gothic_bold"], 34)
    for g in chosen:
        x0, y0, x1, y1 = g.bbox
        cx = r.uniform(x0 + (x1 - x0) * 0.5, x1)
        cy = (y0 + y1) / 2 + r.uniform(-8, 8)
        rad = 62
        col = (210, 30, 30, alpha)
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=col, width=6)
        d.ellipse(
            (cx - rad + 12, cy - rad + 12, cx + rad - 12, cy + rad - 12),
            outline=col,
            width=2,
        )
        word = r.choice(["検収済", "承認", "経理"])
        tb = d.textbbox((0, 0), word, font=font)
        d.text(
            (cx - (tb[2] - tb[0]) / 2, cy - (tb[3] - tb[1]) / 2 - tb[1]),
            word,
            font=font,
            fill=col,
        )
    img.paste(Image.alpha_composite(img.convert("RGBA"), over).convert("RGB"))


def _rotate(
    img: Image.Image, gts: list[GTLine], deg: float
) -> tuple[Image.Image, list[GTLine]]:
    W, H = img.size
    out = img.rotate(deg, resample=Image.BICUBIC, expand=True, fillcolor="white")
    W2, H2 = out.size
    th = math.radians(deg)  # PIL rotates counter-clockwise
    c, s = math.cos(th), math.sin(th)

    def tf(x: float, y: float) -> tuple[float, float]:
        dx, dy = x - W / 2, y - H / 2
        return (c * dx + s * dy + W2 / 2, -s * dx + c * dy + H2 / 2)

    new = []
    for g in gts:
        x0, y0, x1, y1 = g.bbox
        pts = [tf(x0, y0), tf(x1, y0), tf(x1, y1), tf(x0, y1)]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        new.append(GTLine(g.text, (min(xs), min(ys), max(xs), max(ys)), g.fields))
    return out, new


def degrade(
    img: Image.Image, gts: list[GTLine], kind: str, level: int, r: random.Random
) -> tuple[Image.Image, list[GTLine], dict]:
    if level == 0 or kind == "clean":
        return img, gts, {}
    p = LEVELS[kind][level]
    img = img.copy()
    if "n" in p:
        _stamp(img, gts, p["n"], p["alpha"], r)
    if "deg" in p:
        img, gts = _rotate(img, gts, p["deg"] * r.choice([-1, 1]))
    if "radius" in p:
        img = img.filter(ImageFilter.GaussianBlur(p["radius"]))
    if "sigma" in p:
        a = np.asarray(img).astype(np.float32)
        a += np.random.default_rng(r.randint(0, 2**31)).normal(0, p["sigma"], a.shape)
        img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if "scale" in p:
        sc = p["scale"]
        img = img.resize(
            (round(img.width * sc), round(img.height * sc)), Image.BILINEAR
        )
        gts = [GTLine(g.text, tuple(v * sc for v in g.bbox), g.fields) for g in gts]
    if "quality" in p:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=p["quality"])
        img = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    return img, gts, p
