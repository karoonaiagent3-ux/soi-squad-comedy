"""Paper-craft style (spec style "paper"): soft pastel paper cut-outs, no outlines.

Every shape is a "sheet" of paper: it casts a soft shadow on what is under it,
and the finished sprite gets a light paper grain. Shapes are written in a small
SVG-like vocabulary (ellipse / circle / rect / path) in a 360 x 760 design space,
then mapped onto the kit's 600 x 1000 units (feet on y=1000, head centre ~y=332).
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# design space -> kit units
DS, DX, DY = 1.3, 66.0, 72.0

SKIN = "#F4D2C2"
INK = "#3B2E2A"
BROW = "#4A3A33"
BLUSH = (239, 169, 160, 190)


# ------------------------------------------------------------------ shapes
class Shape:
    __slots__ = ("kind", "pts", "fill", "stroke", "sw", "sheet", "alpha")

    def __init__(self, kind, pts, fill=None, stroke=None, sw=0.0, sheet=False, alpha=255):
        self.kind, self.pts, self.fill, self.stroke, self.sw, self.sheet, self.alpha = kind, pts, fill, stroke, sw, sheet, alpha


def E(cx, cy, rx, ry, fill, sheet=True, alpha=255, n=48):
    return Shape("poly", [[(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]],
                 fill=fill, sheet=sheet, alpha=alpha)


def C(cx, cy, r, fill, sheet=True, alpha=255):
    return E(cx, cy, r, r, fill, sheet, alpha, n=32)


def R(x, y, w, h, rx, fill, sheet=True, alpha=255):
    rx = min(rx, w / 2, h / 2)
    pts = []
    for cx, cy, a0 in ((x + w - rx, y + rx, -90), (x + w - rx, y + h - rx, 0), (x + rx, y + h - rx, 90), (x + rx, y + rx, 180)):
        for k in range(7):
            a = math.radians(a0 + 15 * k)
            pts.append((cx + rx * math.cos(a), cy + rx * math.sin(a)))
    return Shape("poly", [pts], fill=fill, sheet=sheet, alpha=alpha)


_TOK = re.compile(r"[MmLlHhVvQqZz]|-?\d*\.?\d+(?:e-?\d+)?")


def _path(d):
    """Parse M/L/H/V/Q/Z (absolute and relative) into a list of point lists."""
    subs, cur, x, y, sx, sy = [], None, 0.0, 0.0, 0.0, 0.0
    toks, i, cmd = _TOK.findall(d), 0, None

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                if cur:
                    cur.append((sx, sy))
                x, y = sx, sy
                continue
        rel = cmd.islower()
        c = cmd.upper()
        if c == "M":
            x, y = (x + num(), y + num()) if rel else (num(), num())
            sx, sy = x, y
            cur = [(x, y)]
            subs.append(cur)
            cmd = "l" if rel else "L"
        elif c == "L":
            x, y = (x + num(), y + num()) if rel else (num(), num())
            cur.append((x, y))
        elif c == "H":
            x = x + num() if rel else num()
            cur.append((x, y))
        elif c == "V":
            y = y + num() if rel else num()
            cur.append((x, y))
        elif c == "Q":
            qx, qy, ex, ey = num(), num(), num(), num()
            if rel:
                qx, qy, ex, ey = x + qx, y + qy, x + ex, y + ey
            for k in range(1, 13):
                u = k / 12
                cur.append(((1 - u) ** 2 * x + 2 * (1 - u) * u * qx + u * u * ex,
                            (1 - u) ** 2 * y + 2 * (1 - u) * u * qy + u * u * ey))
            x, y = ex, ey
    return subs


def P(d, fill, sheet=True, alpha=255):
    return Shape("poly", _path(d), fill=fill, sheet=sheet, alpha=alpha)


def S(d, stroke, w, sheet=False, alpha=255):
    return Shape("stroke", _path(d), stroke=stroke, sw=w, sheet=sheet, alpha=alpha)


def group(shapes, sheet=True, tx=0.0, ty=0.0, rot=0.0):
    """Merge shapes into one sheet (one shared shadow), optionally moved/rotated."""
    out = []
    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    for s in shapes:
        pts = [[(tx + px * ca - py * sa, ty + px * sa + py * ca) for px, py in sub] for sub in s.pts]
        out.append(Shape(s.kind, pts, s.fill, s.stroke, s.sw, False, s.alpha))
    if sheet and out:
        out[0].sheet = "start"
        out[-1].sheet = "end" if len(out) > 1 else True
    return out


# ------------------------------------------------------------------ faces
def face(cx=180, cy=200, rx=118, ry=122, f="neutral", eyes=True, kit=False):
    s = [E(cx - rx + 6, cy + 12, 22, 28, SKIN), E(cx + rx - 6, cy + 12, 22, 28, SKIN), E(cx, cy, rx, ry, SKIN)]
    s += [E(cx - 62, cy + 42, 22, 13, BLUSH[:3], False, BLUSH[3]), E(cx + 62, cy + 42, 22, 13, BLUSH[:3], False, BLUSH[3])]
    if eyes:
        s += face_eyes(cx, cy, f, kit)
    s.append(E(cx, cy + 30, 7, 6, "#E59A8E", False))
    s += face_mouth(cx, cy, f)
    return s


def brows(cx, cy, lift=0, worry=False):
    if worry:
        return [S(f"M{cx-60} {cy-20} q16 -12 32 -6 M{cx+28} {cy-26} q16 -6 32 6", BROW, 6)]
    return [S(f"M{cx-60} {cy-22-lift} q16 -8 32 0 M{cx+28} {cy-22-lift} q16 -8 32 0", BROW, 6)]


def face_eyes(cx, cy, f, kit=False):
    s = []
    L, Rx, y = cx - 44, cx + 44, cy + 8
    if f in ("laugh",):
        s += [S(f"M{L-14} {y+4} q14 -18 28 0 M{Rx-14} {y+4} q14 -18 28 0", INK, 7)]
        s += brows(cx, cy, 6)
    elif f == "shock":
        for ex in (L, Rx):
            s += [E(ex, y, 19, 22, "#FFFFFF", False), E(ex, y + 2, 8, 9, INK, False)]
        s += brows(cx, cy, 14)
    elif f == "dizzy":
        for ex in (L, Rx):
            s += [S(f"M{ex-12} {y-12} L{ex+12} {y+12} M{ex+12} {y-12} L{ex-12} {y+12}", INK, 6)]
        s += brows(cx, cy, 0, worry=True)
    elif f in ("deadpan", "smug") or kit:
        # half-closed lids
        for ex in (L, Rx):
            s += [E(ex, y + 2, 12, 9, INK, False), R(ex - 16, y - 12, 32, 12, 3, SKIN, False)]
            s += [S(f"M{ex-15} {y-1} h30", INK, 5)]
        if kit:
            s += [S(f"M{L-12} {y+18} q12 6 24 0 M{Rx-12} {y+18} q12 6 24 0", "#C7A9A9", 4)]
        if f == "smug":
            s += [S(f"M{cx-60} {cy-18} q16 -4 32 2 M{cx+28} {cy-26} q16 -10 32 -4", BROW, 6)]
        else:
            s += [S(f"M{cx-60} {cy-16} h30 M{cx+30} {cy-16} h30", BROW, 6)]
    else:
        for ex in (L, Rx):
            s += [E(ex, y, 10, 13, INK, False), C(ex + 3, y - 5, 3, "#FFFFFF", False)]
        s += brows(cx, cy)
    return s


def face_mouth(cx, cy, f):
    y = cy + 54
    if f in ("neutral", "talk_closed"):
        return [S(f"M{cx-18} {y} q18 16 36 0", INK, 6)]
    if f == "talk_open":
        return [P(f"M{cx-20} {y-4} q20 -6 40 0 q-2 26 -20 26 q-18 0 -20 -26z", "#8E3F3A", False),
                E(cx, y + 14, 10, 6, "#E88A88", False)]
    if f == "laugh":
        return [P(f"M{cx-30} {y-6} q30 -6 60 0 q-6 38 -30 38 q-24 0 -30 -38z", "#8E3F3A", False),
                E(cx, y + 20, 15, 8, "#E88A88", False)]
    if f == "shock":
        return [E(cx, y + 6, 13, 17, "#8E3F3A", False)]
    if f == "smug":
        return [S(f"M{cx-16} {y+2} q20 8 34 -10", INK, 6)]
    if f == "deadpan":
        return [S(f"M{cx-14} {y+4} h28", INK, 6)]
    if f == "dizzy":
        return [S(f"M{cx-22} {y+4} q6 -8 11 0 q6 8 11 0 q6 -8 11 0 q6 8 11 0", INK, 5)]
    return [S(f"M{cx-18} {y} q18 16 36 0", INK, 6)]


# ------------------------------------------------------------------ bodies
def legs(pants, shoe, y=560, h=130, gap=34, w=56):
    s = []
    for x in (180 - gap - w // 2 - 6, 180 + gap - w // 2 + 6):
        s.append(R(x, y, w, h, 16, pants))
        s.append(P(f"M{x-10} {y+h+24} q0 -34 {w/2+10} -34 q{w/2+10} 0 {w/2+10} 34 z", shoe))
        s.append(S(f"M{x+6} {y+h+10} h{w-12} M{x+10} {y+h+18} h{w-20}", "#FFFFFF", 3, alpha=150))
    return s


def torso(col, y=330, h=260, w=230):
    x = 180 - w / 2
    return [P(f"M{x+20} {y} h{w-40} q30 0 34 40 l14 {h-40} q0 20 -20 20 h-{w+8} q-20 0 -20 -20 l14 -{h-40} q4 -40 34 -40z", col)]


def arm(col, side, y=350):
    x = 180 + side * 128
    if side > 0:
        d = f"M{x-24} {y} q40 10 44 60 l2 140 q0 22 -24 22 q-20 0 -22 -22 l-6 -150z"
    else:
        d = f"M{x+24} {y} q-40 10 -44 60 l-2 140 q0 22 24 22 q20 0 22 -22 l6 -150z"
    return [P(d, col), C(x + 20 * side, y + 228, 22, SKIN)]


# ------------------------------------------------------------------ characters
def benny_shades():
    return group([R(100, 180, 72, 40, 14, "#2E2A30"), R(188, 180, 72, 40, 14, "#2E2A30"),
                  S("M172 196 h16", "#2E2A30", 7), S("M112 188 h18", "#FFFFFF", 5, alpha=120)])


def draw_benny(f, hide=()):
    s = legs("#4E4466", "#3A3340") + torso("#8A79A8")
    s += [S(f"M{x} 340 v240", "#6E5F8E", 4, alpha=180) for x in range(98, 270, 24)]
    s += [P("M150 330 l30 70 l30 -70z", "#FBF6EE"), P("M172 345 l8 10 l8 -10 l-4 120 l-4 14 l-4 -14z", "#E2B85A")]
    s += [P("M120 335 l40 90 l-12 30 l-40 -100z", "#7A6A98"), P("M240 335 l-40 90 l12 30 l40 -100z", "#7A6A98")]
    s += [S("M140 336 q40 40 80 0", "#E2B85A", 5)]
    s += arm("#8A79A8", -1) + arm("#8A79A8", 1)
    shades = "shades" not in hide and f not in ("shock", "dizzy")
    s += face(f=f, eyes=not shades)
    if f in ("laugh", "talk_open"):
        s += [R(186, 254, 10, 9, 2, "#E2B85A", False)]  # gold tooth
    s += [S("M180 82 q-6 -40 22 -44 q18 -2 14 16", INK, 7)]
    if shades:
        s += benny_shades()
    cash = [R(i * 10, -i * 6, 70, 42, 5, "#A9CFA0") for i in range(3)]
    s += group(cash, tx=318, ty=545, rot=-20)
    return s


def sonny_hat():
    s = [P("M30 140 l150 -110 l150 110 q-150 30 -300 0z", "#E7C98E")]
    s += [S(f"M180 34 L{x} 138", "#CFAE70", 3) for x in range(60, 320, 40)]
    s += [C(180, 32, 9, "#CFAE70")]
    return s


def draw_sonny(f, hide=()):
    s = legs("#7A5A44", "#5A4436") + torso("#FBF6EE")
    s += [P("M110 400 h140 l10 190 h-160z", "#8FA57A"), R(156, 420, 48, 36, 6, "#7C9367")]
    s += [P("M228 330 q30 6 30 60 l-4 160 h-26 l4 -150z", "#EDE3D0")]
    s += [S(f"M232 {y} h24", "#D88C7A", 5) for y in (380, 420, 460, 500, 540)]
    s += arm("#FBF6EE", -1) + arm("#FBF6EE", 1)
    tray = [R(80, 520, 200, 40, 10, "#B58A63")]
    for x in range(100, 270, 28):
        tray += [S(f"M{x} 470 v54", "#C9A27A", 4), E(x, 500, 11, 20, "#B0603E")]
    s += group(tray)
    s += face(f=f)
    s += [P("M140 246 q20 -16 40 -4 q20 -12 40 4 q-20 10 -40 2 q-20 8 -40 -2z", "#4A3A33")]
    s += [P("M276 168 q8 12 0 20 q-8 -8 0 -20z", "#9FD3EA", False)]  # sweat drop
    if "hat" not in hide:
        s += sonny_hat()
    else:
        s += [S("M120 96 q60 -30 120 0", BROW, 5)]
    return s


def poppy_hat():
    s = [P("M64 140 q116 -60 232 0 q-10 -100 -116 -100 q-106 0 -116 100z", "#F2C55C"), E(180, 142, 150, 22, "#EDB948")]
    s += group([C(250 + dx, 90 + dy, 13, "#F19BB0") for dx, dy in ((0, -14), (14, 0), (0, 14), (-14, 0))] + [C(250, 90, 9, "#FBE38A")])
    return s


def draw_poppy(f, hide=()):
    s = [P("M70 210 q0 -150 110 -150 q110 0 110 150 l10 140 q-30 20 -50 -10 l-10 -120 h-120 l-10 120 q-20 30 -50 10z", "#5A4136")]
    s += legs(SKIN, "#E88FA0", y=600, h=90, w=40, gap=26)
    s += [P("M90 520 h180 l30 100 h-240z", "#9DB9D9")]
    s += torso("#EFA6B6", h=200, w=210)
    s += [P("M180 400 l14 30 l32 4 l-24 22 l6 32 l-28 -16 l-28 16 l6 -32 l-24 -22 l32 -4z", "#F7D774")]
    s += arm("#EFA6B6", -1) + arm("#EFA6B6", 1)
    tea = [P("M300 470 h56 l-8 100 h-40z", "#D9B99A"), R(302, 470, 52, 14, 4, "#FFFFFF", alpha=180),
           S("M336 470 l14 -60", "#E88FA0", 8), C(318, 550, 7, "#4A3A33"), C(334, 550, 7, "#4A3A33")]
    s += group(tea)
    s += face(f=f)
    if "hat" not in hide:
        s += poppy_hat()
    else:
        s += [P("M70 160 q30 -110 110 -104 q80 -6 110 104 q-60 -50 -110 -40 q-50 -10 -110 40z", "#5A4136")]
    return s


def kit_headphones():
    return group([S("M58 210 q0 -170 122 -170 q122 0 122 170", "#5E6472", 14),
                  R(36, 180, 40, 70, 16, "#7FC7B4"), R(284, 180, 40, 70, 16, "#7FC7B4"),
                  S("M60 240 q10 60 70 56", "#5E6472", 6), C(134, 296, 9, "#5E6472")])


def draw_kit(f, hide=()):
    s = legs("#5E6472", "#F2EFEA") + torso("#A8CFC4", h=280, w=250)
    s += [P("M120 500 h120 v50 h-120z", "#97C1B5"), S("M150 340 v60 M210 340 v60", "#F2EFEA", 6)]
    s += [C(236, 380, 10, "#F2EFEA"), S("M236 374 v12 M230 380 h12", "#E88FA0", 3)]  # plus pin
    s += arm("#A8CFC4", -1) + arm("#A8CFC4", 1)
    console = [R(96, 430, 168, 84, 22, "#5E6472"), R(138, 446, 84, 52, 8, "#9FD8F0"),
               C(116, 472, 8, "#E88FA0"), C(244, 466, 6, "#F7D774"), C(244, 482, 6, "#F7D774"),
               S("M112 514 v24", "#C9C3B8", 3), C(112, 544, 7, "#F2C55C")]
    s += group(console)
    s += [P("M40 220 q0 -190 140 -190 q140 0 140 190 l-10 90 q-130 40 -260 0z", "#A8CFC4")]
    s += face(f=f, rx=110, ry=116, cy=206, kit=f not in ("laugh", "shock", "dizzy"))
    s += [P("M76 130 q30 -50 104 -54 q74 4 104 54 q-40 -20 -60 -10 q-20 -24 -44 -10 q-24 -14 -44 10 q-30 -10 -60 10z", "#3E3431")]
    if "headphones" not in hide:
        s += kit_headphones()
    return s


DRAWERS = {"somchai": draw_sonny, "kit": draw_kit, "ploy": draw_poppy, "boss_nui": draw_benny}
PROPS = {"sonny_hat": sonny_hat, "kit_headphones": kit_headphones, "poppy_hat": poppy_hat, "benny_shades": benny_shades}


# ------------------------------------------------------------------ renderer
def _rgba(c, a=255):
    if isinstance(c, tuple):
        return c[:3] + (a,)
    c = c.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), a)


@lru_cache(maxsize=8)
def _grain(w, h):
    rng = np.random.default_rng(7)
    n = rng.random((h // 2 + 1, w // 2 + 1)).astype(np.float32)
    img = Image.fromarray((n * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR).filter(ImageFilter.GaussianBlur(0.6))
    return np.asarray(img, dtype=np.float32)[:h, :w] / 255.0


def _draw(draw, s, k, u2px):
    col = _rgba(s.fill or s.stroke, s.alpha)
    if s.kind == "poly":
        for sub in s.pts:
            if len(sub) > 2:
                draw.polygon([u2px(x, y) for x, y in sub], fill=col)
    else:
        w = max(1, int(round(s.sw * DS * k)))
        for sub in s.pts:
            pts = [u2px(x, y) for x, y in sub]
            if len(pts) > 1:
                draw.line(pts, fill=col, width=w, joint="curve")
                r = w / 2
                for px, py in (pts[0], pts[-1]):
                    draw.ellipse([px - r, py - r, px + r, py + r], fill=col)


def render(shapes, W, H, scale):
    """Draw shapes onto a W x H RGBA canvas; scale = px per kit unit."""
    k = scale

    def u2px(x, y):
        return ((DX + x * DS) * k, (DY + y * DS) * k)

    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    blur, off = max(1.0, 5 * k), (int(round(3 * k)), int(round(7 * k)))
    i = 0
    while i < len(shapes):
        s = shapes[i]
        if s.sheet:
            # collect one sheet (a lone shape, or a group from "start" to "end")
            run = [s]
            if s.sheet == "start":
                while i + 1 < len(shapes) and run[-1].sheet != "end":
                    i += 1
                    run.append(shapes[i])
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            for r in run:
                _draw(d, r, k, u2px)
            bb = layer.getbbox()
            if bb:
                pad = int(blur * 3) + max(off)
                x0, y0, x1, y1 = max(0, bb[0] - pad), max(0, bb[1] - pad), min(W, bb[2] + pad), min(H, bb[3] + pad)
                a = layer.crop((x0, y0, x1, y1)).getchannel("A").filter(ImageFilter.GaussianBlur(blur))
                shadow = Image.new("RGBA", a.size, (60, 40, 30, 0))
                shadow.putalpha(a.point(lambda v: int(v * 0.30)))
                base.alpha_composite(shadow, (x0 + off[0], y0 + off[1]))
                base.alpha_composite(layer)
        else:
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            _draw(ImageDraw.Draw(layer), s, k, u2px)
            base.alpha_composite(layer)
        i += 1
    # paper grain on the coloured parts only
    arr = np.asarray(base, dtype=np.float32).copy()
    g = _grain(W, H)
    arr[..., :3] *= (0.95 + 0.07 * g)[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
