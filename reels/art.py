"""Flat 'paper cut' illustration style: characters, props and speech bubbles drawn with Pillow.

Every sprite is drawn at 2x and scaled down once, so edges are smooth, then cached.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .config import ASSETS

SS = 2  # supersampling factor
INK = (43, 40, 38, 255)
SKIN = (241, 196, 160, 255)
PANTS = (58, 72, 99, 255)
HAIR = {
    "black": (40, 36, 36, 255), "brown": (110, 72, 45, 255), "blonde": (226, 184, 92, 255),
    "red": (186, 82, 46, 255), "gray": (150, 150, 150, 255),
}
SHIRT = {
    "pink": (236, 150, 160, 255), "blue": (110, 160, 214, 255), "green": (120, 182, 126, 255),
    "yellow": (244, 204, 96, 255), "purple": (160, 130, 200, 255), "red": (220, 90, 84, 255),
    "teal": (84, 176, 170, 255), "orange": (240, 150, 80, 255),
}
RED = (222, 64, 58, 255)
FONT_DIR = ASSETS / "fonts"


@lru_cache(maxsize=32)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT_DIR / name), size)
    if name.startswith("Nunito"):
        try:
            f.set_variation_by_name("Black")
        except Exception:
            pass
    return f


def _down(img: Image.Image) -> Image.Image:
    return img.resize((img.width // SS, img.height // SS), Image.LANCZOS)


class _Pen:
    """Draws in 1x coordinates on a 2x canvas."""

    def __init__(self, w: int, h: int, k: float = 1.0):
        self.k = k * SS
        self.img = Image.new("RGBA", (round(w * self.k), round(h * self.k)), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
        self.ow = max(2, round(5 * self.k * (0.8 if k > 1 else 1.0)))

    def s(self, *v):
        return [x * self.k for x in v]

    def ellipse(self, cx, cy, rx, ry, fill, outline=INK):
        self.d.ellipse(self.s(cx - rx, cy - ry, cx + rx, cy + ry), fill=fill, outline=outline,
                       width=self.ow if outline else 0)

    def rrect(self, x0, y0, x1, y1, r, fill, outline=INK):
        self.d.rounded_rectangle(self.s(x0, y0, x1, y1), r * self.k, fill=fill, outline=outline,
                                 width=self.ow if outline else 0)

    def poly(self, pts, fill, outline=INK):
        self.d.polygon([(x * self.k, y * self.k) for x, y in pts], fill=fill, outline=outline,
                       width=self.ow if outline else 0)

    def line(self, pts, width, fill=INK):
        k = self.k
        self.d.line([(x * k, y * k) for x, y in pts], fill=fill, width=round(width * k), joint="curve")
        for x, y in (pts[0], pts[-1]):  # round caps
            r = width * k / 2
            self.d.ellipse((x * k - r, y * k - r, x * k + r, y * k + r), fill=fill)

    def arc(self, cx, cy, rx, ry, a0, a1, width=5):
        self.d.arc(self.s(cx - rx, cy - ry, cx + rx, cy + ry), a0, a1, fill=INK, width=round(width * self.k))

    def text(self, xy, txt, fnt, fill=INK, anchor="mm"):
        f = ImageFont.truetype(fnt.path, round(fnt.size * self.k))
        self.d.text((xy[0] * self.k, xy[1] * self.k), txt, font=f, fill=fill, anchor=anchor)


def _arm(p: _Pen, shoulder, hand, sleeve):
    p.line([shoulder, hand], 30, INK)
    p.line([shoulder, hand], 21, sleeve)
    p.ellipse(hand[0], hand[1], 17, 17, SKIN)


# ---------------------------------------------------------------- characters
CHAR_W, CHAR_H = 420, 640
CHAR_SCALE = 1.05  # big enough to read on a phone; 0.82 left the frame mostly empty
HEAD_TOP = 106  # y of the top of the hair, in unscaled sprite units


@lru_cache(maxsize=256)
def character(gender: str, hair: str, shirt: str, mood: str, pose: str, flip: bool) -> Image.Image:
    """Character facing right (towards the middle). flip=True mirrors it for the right side."""
    p = _Pen(CHAR_W, CHAR_H, CHAR_SCALE)
    cx = 200
    sh = SHIRT.get(shirt, SHIRT["blue"])
    hc = HAIR.get(hair, HAIR["brown"])

    # long hair goes behind everything
    if gender == "female":
        p.rrect(cx - 92, 150, cx + 92, 350, 60, hc)

    # legs + shoes
    p.rrect(cx - 52, 455, cx - 6, 600, 14, PANTS)
    p.rrect(cx + 6, 455, cx + 52, 600, 14, PANTS)
    p.ellipse(cx - 34, 604, 34, 14, INK, None)
    p.ellipse(cx + 34, 604, 34, 14, INK, None)

    # arms that sit behind the torso
    if pose in ("idle", "point", "facepalm"):
        _arm(p, (cx - 58, 322), (cx - 86, 462), sh)
    if pose == "idle":
        _arm(p, (cx + 58, 322), (cx + 86, 462), sh)
    if pose == "hands_up":
        _arm(p, (cx - 58, 322), (cx - 118, 196), sh)
        _arm(p, (cx + 58, 322), (cx + 118, 196), sh)

    # torso + neck
    p.rrect(cx - 18, 270, cx + 18, 310, 8, SKIN)
    p.rrect(cx - 68, 292, cx + 68, 478, 34, sh)

    # arms in front of the torso
    if pose == "point":
        _arm(p, (cx + 56, 330), (cx + 190, 318), sh)
        p.line([(cx + 196, 318), (cx + 214, 316)], 12, SKIN)  # finger
    if pose == "arms_crossed":
        p.rrect(cx - 82, 360, cx + 82, 412, 26, sh)
        p.ellipse(cx - 78, 386, 17, 17, SKIN)
        p.ellipse(cx + 78, 386, 17, 17, SKIN)
    if pose == "facepalm":
        _arm(p, (cx + 58, 322), (cx + 28, 212), sh)

    # head
    p.ellipse(cx, 200, 86, 86, SKIN)
    # hair on top of head
    if gender == "female":
        p.d.chord(p.s(cx - 90, 108, cx + 90, 250), 180, 360, fill=hc, outline=INK, width=p.ow)
        p.ellipse(cx + 40, 150, 46, 30, hc, None)
    else:
        p.d.chord(p.s(cx - 90, 106, cx + 90, 236), 175, 365, fill=hc, outline=INK, width=p.ow)

    _face(p, cx + 10, 205, mood)
    if pose == "facepalm":  # hand over the eyes, drawn last
        p.ellipse(cx + 28, 200, 30, 24, SKIN)

    img = _down(p.img)
    return img.transpose(Image.FLIP_LEFT_RIGHT) if flip else img


def _face(p: _Pen, fx, fy, mood):
    ex1, ex2, ey = fx - 32, fx + 30, fy
    eye_r = 11 if mood == "shocked" else 8
    p.ellipse(ex1, ey, eye_r, eye_r, INK, None)
    p.ellipse(ex2, ey, eye_r, eye_r, INK, None)
    by = ey - 28
    if mood == "angry":
        p.line([(ex1 - 18, by - 8), (ex1 + 14, by + 6)], 7)
        p.line([(ex2 + 18, by - 8), (ex2 - 14, by + 6)], 7)
        p.arc(fx, fy + 62, 22, 14, 200, 340, 6)
        p.ellipse(fx - 62, fy + 26, 14, 8, (235, 120, 110, 140), None)
        p.ellipse(fx + 58, fy + 26, 14, 8, (235, 120, 110, 140), None)
    elif mood == "sad":
        p.line([(ex1 - 16, by + 4), (ex1 + 12, by - 8)], 6)
        p.line([(ex2 + 16, by + 4), (ex2 - 12, by - 8)], 6)
        p.arc(fx, fy + 64, 20, 12, 200, 340, 6)
        p.poly([(ex2 + 2, ey + 14), (ex2 - 6, ey + 34), (ex2 + 10, ey + 34)], (120, 180, 235, 255), None)
        p.ellipse(ex2 + 2, ey + 36, 8, 8, (120, 180, 235, 255), None)
    elif mood == "shocked":
        p.arc(ex1, by - 6, 16, 10, 200, 340, 6)
        p.arc(ex2, by - 6, 16, 10, 200, 340, 6)
        p.ellipse(fx, fy + 48, 16, 20, INK, None)
    elif mood == "happy":
        p.arc(ex1, by + 4, 14, 8, 200, 340, 6)
        p.arc(ex2, by + 4, 14, 8, 200, 340, 6)
        p.d.chord(p.s(fx - 28, fy + 18, fx + 28, fy + 62), 0, 180, fill=INK)
        p.ellipse(fx - 60, fy + 26, 14, 8, (240, 140, 140, 150), None)
        p.ellipse(fx + 56, fy + 26, 14, 8, (240, 140, 140, 150), None)
    elif mood == "smug":
        p.line([(ex1 - 14, by + 2), (ex1 + 12, by + 2)], 6)
        p.arc(ex2, by - 4, 14, 10, 200, 340, 6)
        p.arc(fx + 8, fy + 30, 22, 16, 20, 120, 6)
    else:  # neutral
        p.line([(ex1 - 12, by), (ex1 + 12, by)], 6)
        p.line([(ex2 - 12, by), (ex2 + 12, by)], 6)
        p.line([(fx - 14, fy + 48), (fx + 14, fy + 48)], 6)


# ---------------------------------------------------------------- props
PROP = 300


@lru_cache(maxsize=32)
def prop(kind: str) -> Image.Image | None:
    if kind in ("none", ""):
        return None
    p = _Pen(PROP, PROP)
    c = PROP // 2
    if kind == "phone":
        p.rrect(c - 62, 30, c + 62, 270, 24, (50, 50, 60, 255))
        p.rrect(c - 48, 56, c + 48, 244, 10, (140, 200, 240, 255), None)
        p.rrect(c - 38, 80, c + 30, 110, 12, (255, 255, 255, 255), None)
        p.rrect(c - 30, 122, c + 38, 152, 12, (110, 220, 130, 255), None)
        p.rrect(c - 38, 164, c + 20, 194, 12, (255, 255, 255, 255), None)
    elif kind == "ring":
        p.d.ellipse(p.s(c - 80, 110, c + 80, 270), outline=INK, width=34 * SS)
        p.d.ellipse(p.s(c - 80, 110, c + 80, 270), outline=(236, 190, 70, 255), width=24 * SS)
        p.poly([(c - 44, 92), (c, 40), (c + 44, 92), (c, 138)], (170, 225, 245, 255))
        p.line([(c - 44, 92), (c + 44, 92)], 4)
    elif kind in ("heart", "broken_heart"):
        col = RED
        p.ellipse(c - 52, 110, 62, 62, col)
        p.ellipse(c + 52, 110, 62, 62, col)
        p.poly([(c - 110, 130), (c + 110, 130), (c, 262)], col)
        p.ellipse(c - 52, 110, 58, 58, col, None)
        p.ellipse(c + 52, 110, 58, 58, col, None)
        p.poly([(c - 104, 128), (c + 104, 128), (c, 254)], col, None)
        if kind == "broken_heart":
            p.line([(c, 62), (c - 22, 120), (c + 18, 160), (c - 12, 210), (c, 250)], 12, (239, 228, 208, 255))
    elif kind == "money":
        for i, dy in enumerate((70, 40, 10)):
            p.rrect(c - 120 + i * 8, 90 + dy, c + 120 + i * 8, 200 + dy, 12, (130, 196, 120, 255))
        p.text((c + 16, 165), "$", font("Anton-Regular.ttf", 90), (60, 120, 60, 255))
    elif kind == "gift":
        p.rrect(c - 100, 120, c + 100, 270, 10, (236, 110, 120, 255))
        p.rrect(c - 112, 90, c + 112, 130, 10, (236, 110, 120, 255))
        p.rrect(c - 16, 90, c + 16, 270, 2, (250, 210, 90, 255))
        p.ellipse(c - 34, 72, 34, 22, (250, 210, 90, 255))
        p.ellipse(c + 34, 72, 34, 22, (250, 210, 90, 255))
    elif kind == "cake":
        p.rrect(c - 110, 170, c + 110, 270, 14, (240, 200, 160, 255))
        p.rrect(c - 80, 100, c + 80, 175, 14, (250, 170, 190, 255))
        p.rrect(c - 8, 44, c + 8, 100, 4, (130, 180, 230, 255))
        p.ellipse(c, 32, 10, 16, (250, 190, 70, 255))
    elif kind == "door":
        p.rrect(c - 86, 20, c + 86, 290, 6, (196, 140, 92, 255))
        p.rrect(c - 62, 50, c + 62, 150, 4, (210, 160, 112, 255))
        p.rrect(c - 62, 170, c + 62, 270, 4, (210, 160, 112, 255))
        p.ellipse(c + 60, 160, 10, 10, (240, 200, 80, 255))
    elif kind == "suitcase":
        p.rrect(c - 50, 70, c + 50, 110, 14, None)
        p.rrect(c - 120, 100, c + 120, 270, 20, (190, 120, 80, 255))
        p.line([(c - 60, 104), (c - 60, 266)], 6)
        p.line([(c + 60, 104), (c + 60, 266)], 6)
    elif kind == "house":
        p.rrect(c - 100, 140, c + 100, 280, 4, (244, 226, 190, 255))
        p.poly([(c - 128, 150), (c, 40), (c + 128, 150)], RED)
        p.rrect(c - 26, 196, c + 26, 280, 4, (150, 100, 70, 255))
    elif kind == "car":
        p.rrect(c - 130, 140, c + 130, 230, 30, (110, 160, 214, 255))
        p.poly([(c - 80, 145), (c - 50, 85), (c + 50, 85), (c + 86, 145)], (170, 210, 240, 255))
        p.ellipse(c - 74, 232, 30, 30, (60, 60, 60, 255))
        p.ellipse(c + 74, 232, 30, 30, (60, 60, 60, 255))
    elif kind == "calendar":
        p.rrect(c - 110, 50, c + 110, 270, 14, (255, 255, 255, 255))
        p.rrect(c - 110, 50, c + 110, 110, 14, RED)
        p.text((c, 192), "!", font("Anton-Regular.ttf", 120), RED)
    elif kind == "wine":
        p.d.chord(p.s(c - 70, 0, c + 70, 170), 0, 180, fill=(170, 40, 70, 255), outline=INK, width=p.ow)
        p.line([(c, 168), (c, 250)], 10)
        p.line([(c - 50, 256), (c + 50, 256)], 10)
    elif kind == "question":
        p.text((c, 160), "?", font("Anton-Regular.ttf", 230), RED)
    else:
        return None
    return _down(p.img)


# ---------------------------------------------------------------- bubbles
@lru_cache(maxsize=64)
def bubble(text: str, tail: str) -> Image.Image:
    """Speech bubble. tail='left'|'right' says which side the tail sits on."""
    f = font("ArchivoBlack-Regular.ttf", 44)
    words, lines, cur = text.upper().split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if f.getlength(trial) > 330 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    lines.append(cur)
    tw = max(f.getlength(line) for line in lines)
    bw, bh = int(tw + 70), 56 * len(lines) + 46
    p = _Pen(bw + 20, bh + 60)
    p.rrect(10, 10, bw + 10, bh + 10, 30, (255, 255, 255, 255))
    tx = 50 if tail == "left" else bw - 30
    p.poly([(tx - 18, bh + 4), (tx + 18, bh + 4), (tx - 6 if tail == "left" else tx + 6, bh + 50)], (255, 255, 255, 255))
    p.d.rectangle(p.s(tx - 15, bh - 2, tx + 15, bh + 9), fill=(255, 255, 255, 255))  # hide seam
    for i, line in enumerate(lines):
        p.text((10 + bw / 2, 10 + 23 + 28 + i * 56), line, f)
    return _down(p.img)


def tag(text: str, style: str = "red", size: int = 46) -> Image.Image:
    """Label box like the reference account's: red box with white text, or white box with ink outline."""
    f = font("Anton-Regular.ttf", size)
    label = text.upper()
    w = int(f.getlength(label)) + 44
    h = int(size * 1.45)
    p = _Pen(w + 10, h + 10)
    if style == "red":
        p.rrect(5, 5, w + 5, h + 5, 10, RED)
        p.text((5 + w / 2, 5 + h / 2 + 2), label, f, (255, 255, 255, 255))
    else:
        p.rrect(5, 5, w + 5, h + 5, 10, (255, 255, 255, 255))
        p.text((5 + w / 2, 5 + h / 2 + 2), label, f)
    return _down(p.img)


def name_tag(label: str) -> Image.Image:
    f = font("ArchivoBlack-Regular.ttf", 34)
    w = int(f.getlength(label.upper())) + 44
    p = _Pen(w + 10, 64)
    p.rrect(5, 5, w + 5, 59, 10, (255, 255, 255, 255))
    p.text((5 + w / 2, 33), label.upper(), f)
    return _down(p.img)


def ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def bob(t: float, phase: float, amp: float = 6) -> int:
    return int(round(amp * math.sin(2 * math.pi * 1.4 * t + phase)))
