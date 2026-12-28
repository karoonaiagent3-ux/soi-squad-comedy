"""Looping procedural backgrounds (original art): night soi, sunset street, neon arcade, rooftop."""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

from soi_squad import KIT_SPEC

from . import scenes_paper

# backgrounds follow the character style: paper characters get paper-craft scenes
PAPER = KIT_SPEC.get("style") == "paper"


def _grad(w, h, top, bottom):
    img = Image.new("RGB", (w, h), top)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        c = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        d.line([(0, y), (w, y)], fill=c)
    return img


def _skyline(d, rng, w, base_y, col, win_on, win_off, hmin, hmax, density=0.55):
    x = -20
    wins = []
    while x < w:
        bw = rng.randint(90, 190)
        bh = rng.randint(hmin, hmax)
        d.rectangle([x, base_y - bh, x + bw, base_y], fill=col)
        if rng.random() < 0.3:
            d.rectangle([x + bw * 0.3, base_y - bh - 40, x + bw * 0.38, base_y - bh], fill=col)
        for wy in range(base_y - bh + 24, base_y - 20, 38):
            for wx in range(x + 14, x + bw - 20, 32):
                on = rng.random() < density
                d.rectangle([wx, wy, wx + 16, wy + 22], fill=win_on if on else win_off)
                if on:
                    wins.append((wx + 8, wy + 11))
        x += bw + rng.randint(6, 30)
    return wins


class Scene:
    """base: static RGB image (world size). lights: animated points drawn each frame."""

    def __init__(self, name: str, w: int, h: int, seed: int):
        self.name = name
        self.w, self.h = w, h
        self.rng = random.Random(seed)
        self.lights: list[tuple] = []  # (x, y, r, color, phase, speed)
        if PAPER and name in scenes_paper.BUILDERS:
            scenes_paper.BUILDERS[name](self)
        else:
            getattr(self, f"_build_{name}")()

    # -------------------------------------------------------------- builders
    def _string_lights(self, y0, sag, cols, n=22):
        d = ImageDraw.Draw(self.base)
        pts = []
        for i in range(n + 1):
            t = i / n
            x = t * self.w
            y = y0 + sag * math.sin(math.pi * t)
            pts.append((x, y))
        d.line(pts, fill=(20, 22, 40), width=4)
        for i, (x, y) in enumerate(pts[1:-1]):
            c = cols[i % len(cols)]
            self.lights.append((x, y + 12, 11, c, self.rng.random() * 6.28, 2 + self.rng.random() * 2))

    def _build_night_soi(self):
        w, h = self.w, self.h
        self.base = _grad(w, h, (16, 20, 58), (36, 52, 120))
        d = ImageDraw.Draw(self.base)
        for _ in range(60):
            x, y = self.rng.randint(0, w), self.rng.randint(0, int(h * .35))
            d.ellipse([x, y, x + 3, y + 3], fill=(200, 210, 255))
        _skyline(d, self.rng, w, int(h * .78), (24, 30, 70), (255, 214, 102), (40, 48, 96), 380, 900)
        self._string_lights(int(h * .40), 70, [(255, 120, 120), (120, 255, 170), (255, 220, 90), (120, 200, 255)])
        self._string_lights(int(h * .47), 50, [(255, 220, 90), (255, 140, 200)])
        d.rectangle([0, int(h * .78), w, h], fill=(30, 30, 52))
        d.line([(0, int(h * .78)), (w, int(h * .78))], fill=(60, 62, 96), width=6)

    def _build_sunset_street(self):
        w, h = self.w, self.h
        self.base = _grad(w, h, (255, 122, 89), (255, 200, 120))
        d = ImageDraw.Draw(self.base)
        cx, cy = int(w * .62), int(h * .52)
        for r, a in [(320, 40), (240, 90), (170, 255)]:
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 236, 150) if a == 255 else (255, 210, 140))
        for k in range(6):
            y = cy + 40 + k * 34
            d.rectangle([cx - 180, y, cx + 180, y + 10 + k * 2], fill=(255, 150, 110))
        _skyline(d, self.rng, w, int(h * .80), (120, 60, 90), (255, 230, 160), (140, 74, 104), 300, 700, .35)
        # power lines
        for k in range(3):
            y = int(h * .30) + k * 26
            d.line([(0, y), (w, y + 60)], fill=(90, 40, 70), width=4)
        self._string_lights(int(h * .44), 40, [(255, 250, 200)], n=16)
        d.rectangle([0, int(h * .80), w, h], fill=(90, 50, 70))

    def _build_neon_arcade(self):
        w, h = self.w, self.h
        self.base = _grad(w, h, (26, 10, 48), (60, 18, 88))
        d = ImageDraw.Draw(self.base)
        horizon = int(h * .72)
        for k in range(14):  # perspective floor grid
            y = horizon + int((k / 13) ** 2 * (h - horizon))
            d.line([(0, y), (w, y)], fill=(255, 80, 200), width=3)
        for k in range(-10, 11):
            d.line([(w / 2 + k * 40, horizon), (w / 2 + k * 260, h)], fill=(80, 220, 255), width=3)
        glow = Image.new("RGB", (w, h), (0, 0, 0))
        g = ImageDraw.Draw(glow)
        for (x0, y0, x1, y1, c) in [(.08, .18, .42, .34, (255, 70, 200)), (.55, .12, .92, .30, (70, 230, 255)),
                                    (.20, .42, .48, .58, (255, 230, 80)), (.62, .40, .90, .60, (120, 255, 140))]:
            g.rounded_rectangle([x0 * w, y0 * h, x1 * w, y1 * h], radius=26, outline=c, width=14)
        self.base = Image.blend(self.base, Image.eval(glow.filter(ImageFilter.GaussianBlur(18)), lambda v: v), .5)
        self.base.paste(glow, (0, 0), glow.convert("L").point(lambda v: 255 if v > 30 else 0))
        for _ in range(26):
            x, y = self.rng.randint(0, w), self.rng.randint(0, int(h * .7))
            c = self.rng.choice([(255, 80, 200), (80, 220, 255), (255, 230, 80)])
            self.lights.append((x, y, 6, c, self.rng.random() * 6.28, 3 + self.rng.random() * 3))

    def _build_rooftop(self):
        w, h = self.w, self.h
        self.base = _grad(w, h, (8, 12, 40), (40, 34, 92))
        d = ImageDraw.Draw(self.base)
        d.ellipse([w * .70, h * .10, w * .70 + 170, h * .10 + 170], fill=(250, 244, 210))
        d.ellipse([w * .70 + 40, h * .10 - 10, w * .70 + 200, h * .10 + 150], fill=(8, 12, 40))
        for _ in range(110):
            x, y = self.rng.randint(0, w), self.rng.randint(0, int(h * .55))
            self.lights.append((x, y, 3, (230, 236, 255), self.rng.random() * 6.28, 1 + self.rng.random() * 3))
        _skyline(d, self.rng, w, int(h * .70), (18, 22, 60), (255, 200, 110), (30, 36, 80), 200, 520, .5)
        # water tank + antenna
        d.rectangle([w * .08, h * .50, w * .26, h * .66], fill=(40, 44, 80), outline=(70, 74, 120), width=6)
        d.line([(w * .85, h * .45), (w * .85, h * .72)], fill=(70, 74, 120), width=8)
        self.lights.append((w * .85, h * .45, 10, (255, 60, 60), 0, 2.5))
        d.rectangle([0, int(h * .72), w, h], fill=(52, 50, 80))
        for x in range(0, w, 70):  # railing
            d.line([(x, h * .66), (x, h * .72)], fill=(110, 110, 150), width=6)
        d.line([(0, h * .66), (w, h * .66)], fill=(130, 130, 170), width=10)

    # -------------------------------------------------------------- per frame
    def frame(self, t: float) -> Image.Image:
        img = self.base.copy()
        if not self.lights:
            return img
        if PAPER:  # soft glow that fades in and out over the paper (never darker than the paper)
            ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            for (x, y, r, c, ph, sp) in self.lights:
                k = 0.5 + 0.5 * math.sin(ph + t * sp)
                rr = r * (0.85 + 0.3 * k)
                d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=tuple(c) + (int(60 + 180 * k),))
            img = img.convert("RGBA")
            img.alpha_composite(ov)
            return img.convert("RGB")
        d = ImageDraw.Draw(img)
        for (x, y, r, c, ph, sp) in self.lights:
            k = 0.55 + 0.45 * math.sin(ph + t * sp)  # loops seamlessly
            cc = tuple(int(v * k) for v in c)
            rr = r * (0.8 + 0.4 * k)
            d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=cc)
        return img
