"""Paper-craft versions of the four backgrounds (used when the kit style is "paper").

Same scene names as scenes.py. Every element is a cut-paper sheet with a soft
shadow, in the pastel palette of the paper characters, then a light paper grain.
The animated lights are kept (lanterns, windows, stars) so the loop still breathes.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def _hex(c):
    if isinstance(c, tuple):
        return c
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


class Paper:
    """Draw sheets of paper onto an RGB base; each sheet casts a soft shadow."""

    def __init__(self, base: Image.Image, shadow=(60, 40, 30), strength=0.32, blur=9, off=(4, 10)):
        self.img = base.convert("RGBA")
        self.w, self.h = base.size
        self.shadow, self.strength, self.blur, self.off = shadow, strength, blur, off

    def sheet(self, draw_fn, shadow=True):
        layer = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        draw_fn(ImageDraw.Draw(layer))
        bb = layer.getbbox()
        if not bb:
            return
        if shadow:
            pad = self.blur * 3 + max(self.off)
            x0, y0 = max(0, bb[0] - pad), max(0, bb[1] - pad)
            x1, y1 = min(self.w, bb[2] + pad), min(self.h, bb[3] + pad)
            a = layer.crop((x0, y0, x1, y1)).getchannel("A").filter(ImageFilter.GaussianBlur(self.blur))
            sh = Image.new("RGBA", a.size, self.shadow + (0,))
            sh.putalpha(a.point(lambda v: int(v * self.strength)))
            self.img.alpha_composite(sh, (x0 + self.off[0], y0 + self.off[1]))
        self.img.alpha_composite(layer)

    def finish(self) -> Image.Image:
        arr = np.asarray(self.img.convert("RGB"), dtype=np.float32)
        rng = np.random.default_rng(11)
        n = rng.random((self.h // 2 + 1, self.w // 2 + 1)).astype(np.float32)
        g = np.asarray(Image.fromarray((n * 255).astype(np.uint8)).resize((self.w, self.h), Image.BILINEAR),
                       dtype=np.float32)[: self.h, : self.w] / 255.0
        arr *= (0.955 + 0.06 * g)[..., None]
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def _bands(w, h, cols, y0=0.0, y1=1.0):
    """Sky made of soft horizontal paper bands (not a smooth gradient)."""
    img = Image.new("RGB", (w, h), _hex(cols[-1]))
    d = ImageDraw.Draw(img)
    n = len(cols)
    for i, c in enumerate(cols):
        top = int(h * (y0 + (y1 - y0) * i / n))
        d.rectangle([0, top, w, h], fill=_hex(c))
    return img


def _wave(w, y, amp, period, phase=0.0, bottom=None):
    pts = [(x, y + amp * math.sin(x / period + phase)) for x in range(-10, w + 20, 20)]
    return pts + [(w + 20, bottom), (-10, bottom)]


def _shophouses(p: Paper, rng, base_y, hmin, hmax, wall_cols, roof_col, win_col, awning_cols, lights=None,
                win_glow=None, scale=1.0):
    w = p.w
    x = -30
    while x < w:
        bw = int(rng.randint(200, 300) * scale)
        bh = int(rng.randint(hmin, hmax))
        wall = rng.choice(wall_cols)
        top = base_y - bh

        def house(d, x=x, bw=bw, top=top, wall=wall):
            d.rectangle([x, top, x + bw, base_y], fill=_hex(wall))
            d.polygon([(x - 14, top), (x + bw + 14, top), (x + bw - 6, top - 30), (x + 6, top - 30)], fill=_hex(roof_col))
        p.sheet(house)
        # windows (each a little paper cut-out)
        rows = max(1, int((bh - 200) / 150))
        for r in range(rows):
            wy = top + 50 + r * 150
            for k in range(2):
                ww = int(bw * 0.3)
                wx = x + int(bw * 0.12) + k * int(bw * 0.46)
                lit = win_glow is not None and rng.random() < 0.55
                col = win_glow if lit else win_col

                def win(d, wx=wx, wy=wy, ww=ww, col=col):
                    d.rounded_rectangle([wx, wy, wx + ww, wy + 96], radius=12, fill=_hex(col))
                    d.line([(wx + ww // 2, wy), (wx + ww // 2, wy + 96)], fill=_hex(roof_col), width=4)
                p.sheet(win)
                if lit and lights is not None and rng.random() < 0.4:
                    lights.append((wx + ww // 2, wy + 48, 10, _hex(win_glow), rng.random() * 6.28, 0.6 + rng.random()))
        # shop awning at street level
        ac = rng.choice(awning_cols)

        def awning(d, x=x, bw=bw, ac=ac):
            ay = base_y - 190
            d.polygon([(x + 8, ay), (x + bw - 8, ay), (x + bw + 10, ay + 70), (x - 10, ay + 70)], fill=_hex(ac))
            for s in range(0, bw, 44):
                d.polygon([(x + s, ay + 70), (x + s + 22, ay + 70), (x + s + 11, ay + 88)], fill=_hex(ac))
        p.sheet(awning)
        x += bw + rng.randint(8, 24)


def _lantern_string(p: Paper, lights, rng, y0, sag, cols, n=9, cord="#7A6656"):
    w = p.w
    pts = [(w * i / 40, y0 + sag * math.sin(math.pi * i / 40)) for i in range(41)]

    def cord_fn(d):
        d.line(pts, fill=_hex(cord), width=5)
    p.sheet(cord_fn, shadow=True)
    for i in range(1, n + 1):
        t = i / (n + 1)
        x, y = w * t, y0 + sag * math.sin(math.pi * t)
        c = cols[i % len(cols)]

        def lantern(d, x=x, y=y, c=c):
            d.line([(x, y), (x, y + 18)], fill=_hex(cord), width=4)
            d.ellipse([x - 30, y + 18, x + 30, y + 92], fill=_hex(c))
            d.rectangle([x - 18, y + 14, x + 18, y + 24], fill=_hex("#7A6656"))
            d.rectangle([x - 18, y + 88, x + 18, y + 96], fill=_hex("#7A6656"))
            for k in (-14, 0, 14):
                d.line([(x + k, y + 24), (x + k * 1.2, y + 88)], fill=tuple(max(0, v - 30) for v in _hex(c)), width=3)
        p.sheet(lantern)
        lights.append((x, y + 55, 14, tuple(min(255, v + 40) for v in _hex(c)), rng.random() * 6.28, 1.5 + rng.random()))


def _bunting(p: Paper, y0, sag, cols, n=16, cord="#7A6656"):
    w = p.w
    pts = [(w * i / 40, y0 + sag * math.sin(math.pi * i / 40)) for i in range(41)]

    def fn(d):
        d.line(pts, fill=_hex(cord), width=4)
        for i in range(n):
            t = (i + 0.5) / n
            x, y = w * t, y0 + sag * math.sin(math.pi * t)
            d.polygon([(x - 30, y), (x + 30, y), (x, y + 62)], fill=_hex(cols[i % len(cols)]))
    p.sheet(fn)


def _clouds(p: Paper, rng, n, y_range, col, s=1.0):
    for _ in range(n):
        cx, cy = rng.randint(0, p.w), rng.randint(*y_range)
        k = rng.uniform(0.7, 1.2) * s

        def cloud(d, cx=cx, cy=cy, k=k):
            for dx, dy, r in ((-90, 10, 60), (-20, -20, 80), (60, 0, 66), (120, 20, 46)):
                d.ellipse([cx + dx * k - r * k, cy + dy * k - r * k, cx + dx * k + r * k, cy + dy * k + r * k], fill=_hex(col))
            d.rectangle([cx - 150 * k, cy + 10 * k, cx + 166 * k, cy + 66 * k], fill=_hex(col))
        p.sheet(cloud)


def _sign_icon(d, box, icon):
    x0, y0, x1, y1 = box
    cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, min(x1 - x0, y1 - y0) * 0.28
    white = _hex("#FFF7EC")
    if icon == "heart":
        d.ellipse([cx - r, cy - r * .8, cx, cy + r * .2], fill=white)
        d.ellipse([cx, cy - r * .8, cx + r, cy + r * .2], fill=white)
        d.polygon([(cx - r * .97, cy - r * .1), (cx + r * .97, cy - r * .1), (cx, cy + r)], fill=white)
    elif icon == "star":
        pts = []
        for k in range(10):
            a = -math.pi / 2 + k * math.pi / 5
            rr = r if k % 2 == 0 else r * .45
            pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
        d.polygon(pts, fill=white)
    elif icon == "pad":
        d.rounded_rectangle([cx - r * 1.5, cy - r * .6, cx + r * 1.5, cy + r * .6], radius=r * .6, fill=white)
        d.rectangle([cx - r * 1.05, cy - r * .1, cx - r * .45, cy + r * .1], fill=_hex("#5C4F84"))
        d.rectangle([cx - r * .85, cy - r * .3, cx - r * .65, cy + r * .3], fill=_hex("#5C4F84"))
        d.ellipse([cx + r * .5, cy - r * .3, cx + r * .8, cy], fill=_hex("#F19BB0"))
        d.ellipse([cx + r * .85, cy, cx + r * 1.15, cy + r * .3], fill=_hex("#F2C55C"))
    elif icon == "cherry":
        for dx in (-r * .5, r * .45):
            d.ellipse([cx + dx - r * .4, cy + r * .1, cx + dx + r * .4, cy + r * .9], fill=_hex("#F07A8A"))
        d.line([(cx - r * .5, cy + r * .1), (cx + r * .1, cy - r * .8), (cx + r * .45, cy + r * .1)], fill=_hex("#5E8A55"), width=8)
        d.ellipse([cx + r * .05, cy - r * .95, cx + r * .6, cy - r * .6], fill=_hex("#7FB070"))


# ------------------------------------------------------------------ scenes
def night_soi(scene):
    w, h, rng = scene.w, scene.h, scene.rng
    p = Paper(_bands(w, h, ["#3D4A7A", "#46548A", "#526198", "#5E6EA4"], 0, 0.8), shadow=(15, 15, 40), strength=0.38)
    p.sheet(lambda d: d.ellipse([w * .68, h * .07, w * .68 + 230, h * .07 + 230], fill=_hex("#F6E7BE")))
    for _ in range(40):
        scene.lights.append((rng.randint(0, w), rng.randint(0, int(h * .32)), 4, (246, 231, 190), rng.random() * 6.28, 1 + rng.random() * 2))
    _clouds(p, rng, 3, (int(h * .12), int(h * .28)), "#6A79AE")
    _shophouses(p, rng, int(h * .80), 560, 1000, ["#8E84A8", "#7F8AB0", "#9A8FA8"], "#5A5F8A", "#545A86",
                ["#B98FA0", "#8FA5B8", "#A6B48F"], lights=scene.lights, win_glow="#F7D58C", scale=1.0)
    _lantern_string(p, scene.lights, rng, int(h * .34), 80, ["#F19BB0", "#F2C55C", "#A8CFC4", "#F2A472"])
    p.sheet(lambda d: d.polygon(_wave(w, h * .80, 6, 120, 0, h), fill=_hex("#4B4F72")))
    p.sheet(lambda d: d.rectangle([0, h * .86, w, h], fill=_hex("#3F4366")))
    scene.base = p.finish()


def sunset_street(scene):
    w, h, rng = scene.w, scene.h, scene.rng
    p = Paper(_bands(w, h, ["#F4B39A", "#F6C2A0", "#F8D2A8", "#F9E0B4"], 0, 0.75), shadow=(120, 60, 50), strength=0.28)
    cx, cy = int(w * .64), int(h * .36)
    p.sheet(lambda d: d.ellipse([cx - 230, cy - 230, cx + 230, cy + 230], fill=_hex("#F7DE8A")))
    p.sheet(lambda d: d.ellipse([cx - 160, cy - 160, cx + 160, cy + 160], fill=_hex("#F9EAA8")))
    _clouds(p, rng, 4, (int(h * .10), int(h * .30)), "#FBE6D2")
    p.sheet(lambda d: d.polygon(_wave(w, h * .50, 30, 220, 1.0, h), fill=_hex("#E8A79A")))  # far hills of roofs
    for k in range(3):  # power lines
        y = int(h * .24) + k * 28
        p.sheet(lambda d, y=y: d.line([(0, y), (w, y + 70)], fill=_hex("#8C6A66"), width=4))
    _shophouses(p, rng, int(h * .80), 480, 860, ["#E9C3A8", "#DDB49C", "#F0D2B8"], "#C97F72", "#F6E9DA",
                ["#9DB9D9", "#EFA6B6", "#A9C69A"], scale=1.05)
    _bunting(p, int(h * .40), 50, ["#F19BB0", "#F2C55C", "#A8CFC4", "#9DB9D9"])
    p.sheet(lambda d: d.rectangle([0, h * .80, w, h], fill=_hex("#B9A08C")))
    p.sheet(lambda d: d.rectangle([0, h * .86, w, h], fill=_hex("#A98F7C")))
    scene.base = p.finish()


def neon_arcade(scene):
    """Paper arcade: lavender wall, cut-out signs that glow softly."""
    w, h, rng = scene.w, scene.h, scene.rng
    p = Paper(_bands(w, h, ["#7D6EA6", "#8778AE", "#9183B6", "#9C8EBE"], 0, 0.72), shadow=(40, 25, 60), strength=0.36)
    signs = [(.06, .10, .46, .24, "#F19BB0", "heart"), (.54, .08, .94, .22, "#9FD8F0", "pad"),
             (.12, .30, .44, .42, "#F2C55C", "star"), (.58, .28, .90, .42, "#A9DDA0", "cherry")]
    for x0, y0, x1, y1, c, _ in signs:
        def sign(d, x0=x0, y0=y0, x1=x1, y1=y1, c=c):
            d.rounded_rectangle([x0 * w, y0 * h, x1 * w, y1 * h], radius=40, fill=_hex("#5C4F84"))
            d.rounded_rectangle([x0 * w + 22, y0 * h + 22, x1 * w - 22, y1 * h - 22], radius=28, fill=_hex(c))
        p.sheet(sign)
        p.sheet(lambda d, b=(x0 * w, y0 * h, x1 * w, y1 * h), icon=_: _sign_icon(d, b, icon))
        for k in range(8):  # bulbs around each sign
            t = k / 8
            bx = x0 * w + 30 + (x1 - x0) * w * t
            scene.lights.append((bx, y0 * h + 10, 8, (255, 240, 190), rng.random() * 6.28, 3 + rng.random() * 2))
    # arcade cabinets
    for i, c in enumerate(["#EFA6B6", "#9DB9D9", "#F2C55C", "#A8CFC4", "#C9A8E0"]):
        x = -40 + i * (w + 80) / 5
        cw = (w + 80) / 5 - 30

        def cab(d, x=x, c=c, cw=cw):
            top = h * .50
            d.polygon([(x, top + 60), (x + cw, top), (x + cw, h * .82), (x, h * .82)], fill=_hex(c))
            d.rounded_rectangle([x + 30, top + 110, x + cw - 30, top + 330], radius=18, fill=_hex("#3E3A5E"))
            d.rounded_rectangle([x + 46, top + 126, x + cw - 46, top + 314], radius=12, fill=_hex("#9FD8F0"))
            d.ellipse([x + cw / 2 - 26, top + 380, x + cw / 2 + 26, top + 432], fill=_hex("#F19BB0"))
        p.sheet(cab)
        scene.lights.append((x + cw / 2, h * .50 + 220, 40, (200, 240, 255), rng.random() * 6.28, 2 + rng.random()))
    p.sheet(lambda d: d.rectangle([0, h * .82, w, h], fill=_hex("#5C4F84")))
    for k in range(0, w, 120):  # checker floor strip
        p.sheet(lambda d, k=k: d.rectangle([k, h * .82, k + 60, h * .86], fill=_hex("#6E6196")), shadow=False)
    scene.base = p.finish()
    # paper-style glow: lights are drawn as soft pastel dots, keep them small
    scene.lights = [(x, y, min(r, 14), c, ph, sp) for (x, y, r, c, ph, sp) in scene.lights]


def rooftop(scene):
    w, h, rng = scene.w, scene.h, scene.rng
    p = Paper(_bands(w, h, ["#2F3A68", "#3A4676", "#465386", "#536196"], 0, 0.7), shadow=(10, 12, 35), strength=0.4)
    mx, my = int(w * .72), int(h * .10)

    def moon(d):
        d.ellipse([mx, my, mx + 200, my + 200], fill=_hex("#F6E7BE"))
        d.ellipse([mx + 60, my - 20, mx + 250, my + 170], fill=_hex("#2F3A68"))
    p.sheet(moon)
    for _ in range(90):
        scene.lights.append((rng.randint(0, w), rng.randint(0, int(h * .5)), 4, (236, 236, 255), rng.random() * 6.28, 1 + rng.random() * 3))
    _clouds(p, rng, 3, (int(h * .18), int(h * .36)), "#4E5B90", s=1.2)
    # far city: flat cut-out towers
    x = -20
    while x < w:
        bw, bh = rng.randint(120, 220), rng.randint(260, 640)
        col = rng.choice(["#4A5584", "#55618F", "#5F6B98"])
        p.sheet(lambda d, x=x, bw=bw, bh=bh, col=col: d.rectangle([x, h * .70 - bh, x + bw, h * .70], fill=_hex(col)))
        for wy in range(int(h * .70 - bh + 30), int(h * .70 - 30), 60):
            for wx in range(x + 20, x + bw - 30, 46):
                if rng.random() < 0.35:
                    scene.lights.append((wx + 10, wy + 14, 8, (247, 213, 140), rng.random() * 6.28, 0.5 + rng.random()))
        x += bw + rng.randint(10, 30)

    def tank(d):
        d.rounded_rectangle([w * .06, h * .46, w * .28, h * .62], radius=30, fill=_hex("#8C97C0"))
        for k in range(1, 4):
            d.line([(w * .06, h * .46 + k * h * .04), (w * .28, h * .46 + k * h * .04)], fill=_hex("#7480AE"), width=6)
        d.rectangle([w * .08, h * .62, w * .10, h * .70], fill=_hex("#6A75A2"))
        d.rectangle([w * .24, h * .62, w * .26, h * .70], fill=_hex("#6A75A2"))
    p.sheet(tank)
    p.sheet(lambda d: d.rectangle([w * .84, h * .42, w * .86, h * .70], fill=_hex("#8C97C0")))
    scene.lights.append((w * .85, h * .42, 12, (255, 130, 130), 0, 2.5))
    _bunting(p, int(h * .52), 40, ["#F19BB0", "#F2C55C", "#A8CFC4"], n=12)
    p.sheet(lambda d: d.rectangle([0, h * .72, w, h], fill=_hex("#6E6A92")))

    def rail(d):
        d.rectangle([0, h * .655, w, h * .668], fill=_hex("#B8B4D6"))
        for x in range(0, w, 80):
            d.rectangle([x, h * .66, x + 12, h * .72], fill=_hex("#B8B4D6"))
    p.sheet(rail)
    scene.base = p.finish()


BUILDERS = {"night_soi": night_soi, "sunset_street": sunset_street, "neon_arcade": neon_arcade, "rooftop": rooftop}
