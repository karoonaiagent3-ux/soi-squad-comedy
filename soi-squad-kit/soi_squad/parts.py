"""Soi Squad character parts.

Every face, body and prop of every character lives here. Coordinates are in the
kit's LOCAL UNITS (see spec.json -> units): a 600 x 1000 box, feet on y=1000,
centre line x=300. The rig (rig.py) scales these to pixels.

Rules (see AGENT.md): never simplify a character, never redraw one elsewhere.
Add a new face / body / prop only here, register it in spec.json and bump
spec_version.
"""
from __future__ import annotations

import math

OL = (20, 20, 31, 255)  # outline ink
WHITE = (255, 255, 255, 255)
SKIN = (255, 255, 255, 255)  # Soi Squad heads are white, like the badge


def rgba(hex_or_tuple, a=255):
    if isinstance(hex_or_tuple, tuple):
        return hex_or_tuple if len(hex_or_tuple) == 4 else (*hex_or_tuple, a)
    h = hex_or_tuple.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


class Pen:
    """Draws in local units on a (super-sampled) pixel canvas."""

    def __init__(self, draw, scale, ox=0.0, oy=0.0, outline_w=7.0):
        self.d = draw
        self.s = scale
        self.ox = ox
        self.oy = oy
        self.ow = outline_w

    def P(self, x, y):
        return (self.ox + x * self.s, self.oy + y * self.s)

    def W(self, w):
        return max(1, int(round(w * self.s)))

    def ellipse(self, cx, cy, rx, ry, fill, outline=OL, w=None):
        x0, y0 = self.P(cx - rx, cy - ry)
        x1, y1 = self.P(cx + rx, cy + ry)
        self.d.ellipse([x0, y0, x1, y1], fill=rgba(fill) if fill else None,
                       outline=outline, width=self.W(self.ow if w is None else w) if outline else 0)

    def rrect(self, x0, y0, x1, y1, r, fill, outline=OL, w=None):
        a = self.P(x0, y0)
        b = self.P(x1, y1)
        self.d.rounded_rectangle([a[0], a[1], b[0], b[1]], radius=r * self.s,
                                 fill=rgba(fill) if fill else None, outline=outline,
                                 width=self.W(self.ow if w is None else w) if outline else 0)

    def poly(self, pts, fill, outline=OL, w=None):
        pp = [self.P(x, y) for x, y in pts]
        self.d.polygon(pp, fill=rgba(fill) if fill else None)
        if outline:
            self.line(pts + [pts[0]], outline, self.ow if w is None else w)

    def line(self, pts, color=OL, w=None):
        pp = [self.P(x, y) for x, y in pts]
        ww = self.W(self.ow if w is None else w)
        self.d.line(pp, fill=rgba(color), width=ww, joint="curve")
        r = ww / 2.0
        for (x, y) in (pp[0], pp[-1]):
            self.d.ellipse([x - r, y - r, x + r, y + r], fill=rgba(color))

    def arc(self, cx, cy, rx, ry, a0, a1, color=OL, w=None, steps=24):
        pts = []
        for i in range(steps + 1):
            t = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append((cx + rx * math.cos(t), cy + ry * math.sin(t)))
        self.line(pts, color, w)

    def curve(self, p0, p1, p2, color=OL, w=None, steps=20):
        """Quadratic bezier stroke."""
        pts = []
        for i in range(steps + 1):
            t = i / steps
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
            pts.append((x, y))
        self.line(pts, color, w)

    def blob(self, pts, fill, outline=OL, w=None, steps=10):
        """Closed smooth shape through control points (Chaikin-ish)."""
        P = list(pts)
        for _ in range(3):
            Q = []
            n = len(P)
            for i in range(n):
                a, b = P[i], P[(i + 1) % n]
                Q.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
                Q.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
            P = Q
        self.poly(P, fill, outline, w)


# ---------------------------------------------------------------- shared parts
HEAD_C = (300, 330)
HEAD_R = 168


def head_base(p: Pen):
    p.ellipse(*HEAD_C, HEAD_R, HEAD_R * 0.97, SKIN)


def dot_eyes(p: Pen, y=335, dx=62, r=15, look=0):
    for sx in (-1, 1):
        cx = 300 + sx * dx + look
        p.ellipse(cx, y, r, r * 1.08, OL, outline=None)
        p.ellipse(cx - r * 0.35, y - r * 0.4, r * 0.32, r * 0.32, WHITE, outline=None)


def happy_eyes(p: Pen, y=335, dx=62):
    for sx in (-1, 1):
        p.arc(300 + sx * dx, y + 8, 22, 18, 200, 340, OL, 8)


def x_eyes(p: Pen, y=335, dx=62):
    for sx in (-1, 1):
        cx = 300 + sx * dx
        p.line([(cx - 16, y - 16), (cx + 16, y + 16)], OL, 8)
        p.line([(cx - 16, y + 16), (cx + 16, y - 16)], OL, 8)


def shock_eyes(p: Pen, y=330, dx=64):
    for sx in (-1, 1):
        cx = 300 + sx * dx
        p.ellipse(cx, y, 30, 34, WHITE, OL, 6)
        p.ellipse(cx, y + 2, 10, 11, OL, outline=None)


def half_lid_eyes(p: Pen, y=340, dx=62, lid=0.55, bags=True, bag_col="#B7A6E0"):
    for sx in (-1, 1):
        cx = 300 + sx * dx
        p.ellipse(cx, y, 22, 20, WHITE, OL, 5)
        p.ellipse(cx, y + 5, 10, 10, OL, outline=None)
        # eyelid
        top = y - 20
        lid_y = top + 40 * lid
        p.poly([(cx - 24, top - 4), (cx + 24, top - 4), (cx + 24, lid_y), (cx - 24, lid_y)],
               SKIN, outline=None)
        p.line([(cx - 24, lid_y), (cx + 24, lid_y)], OL, 6)
        if bags:
            p.arc(cx, y + 22, 20, 8, 20, 160, bag_col, 5)
            p.arc(cx, y + 31, 16, 6, 30, 150, bag_col, 4)


def cheeks(p: Pen, col="#FFB3C7", y=392, dx=105):
    for sx in (-1, 1):
        p.ellipse(300 + sx * dx, y, 24, 13, rgba(col, 200), outline=None)


def sweat_drop(p: Pen, x=438, y=300, s=1.0):
    p.blob([(x, y - 34 * s), (x + 16 * s, y), (x + 12 * s, y + 18 * s), (x, y + 24 * s),
            (x - 12 * s, y + 18 * s), (x - 16 * s, y)], "#8FD3FF", OL, 4)
    p.ellipse(x - 5 * s, y + 6 * s, 4 * s, 6 * s, WHITE, outline=None)


def mouth(p: Pen, kind, y=430, w=40, col="#B3242F"):
    if kind == "frown":
        p.arc(300, y + 22, w, 22, 200, 340, OL, 7)
    elif kind == "flat":
        p.line([(300 - w * 0.6, y), (300 + w * 0.6, y)], OL, 7)
    elif kind == "smile":
        p.arc(300, y - 12, w, 22, 20, 160, OL, 7)
    elif kind == "smirk":
        p.curve((300 - w * 0.7, y + 2), (300 + 5, y + 12), (300 + w * 0.9, y - 12), OL, 7)
    elif kind == "open":
        p.blob([(300 - w, y - 8), (300 + w, y - 8), (300 + w * 0.7, y + 26), (300, y + 36),
                (300 - w * 0.7, y + 26)], col, OL, 6)
        p.ellipse(300, y + 22, w * 0.45, 9, "#FF7A8A", outline=None)
    elif kind == "talk_small":
        p.ellipse(300, y + 4, w * 0.45, 14, col, OL, 6)
    elif kind == "O":
        p.ellipse(300, y + 10, 18, 24, col, OL, 6)
    elif kind == "laugh":
        p.blob([(300 - w * 1.3, y - 14), (300 + w * 1.3, y - 14), (300 + w, y + 34),
                (300, y + 50), (300 - w, y + 34)], col, OL, 6)
        p.ellipse(300, y + 32, w * 0.6, 12, "#FF7A8A", outline=None)
        p.rrect(300 - w * 1.0, y - 12, 300 + w * 1.0, y + 2, 4, WHITE, outline=None)
    elif kind == "wavy":
        pts = [(300 - w + i * (2 * w / 8), y + (6 if i % 2 else -6)) for i in range(9)]
        p.line(pts, OL, 6)


# ================================================================ UNCLE SONNY
SONNY = {
    "hat": "#E8B35C", "hat_dark": "#B9802F", "apron": "#3FBF4F", "apron_dark": "#2C9A3B",
    "shirt": "#FFFFFF", "pants": "#5B4636", "towel": "#FFFFFF", "stripe": "#E2403A",
    "tray": "#B8BEC8", "pork": "#9C4E22", "stick": "#E9C98B", "bag": "#B7A6E0",
}


def sonny_body(p: Pen):
    c = SONNY
    # legs + sandals
    p.rrect(222, 850, 292, 965, 18, c["pants"])
    p.rrect(308, 850, 378, 965, 18, c["pants"])
    p.rrect(206, 955, 296, 992, 14, "#7A5A3A")
    p.rrect(304, 955, 394, 992, 14, "#7A5A3A")
    # shirt torso + sleeves
    p.blob([(190, 500), (410, 500), (438, 640), (420, 870), (180, 870), (162, 640)], c["shirt"])
    p.blob([(178, 505), (120, 590), (150, 640), (205, 590)], c["shirt"])
    p.blob([(422, 505), (480, 590), (450, 640), (395, 590)], c["shirt"])
    # apron
    p.poly([(228, 560), (372, 560), (392, 880), (208, 880)], c["apron"])
    p.line([(232, 560), (250, 498)], c["apron_dark"], 12)
    p.line([(368, 560), (350, 498)], c["apron_dark"], 12)
    p.rrect(262, 600, 338, 650, 8, c["apron_dark"], OL, 5)  # pocket
    # red-striped towel on his LEFT shoulder (viewer's right)
    p.poly([(352, 486), (410, 492), (428, 660), (384, 668)], c["towel"])
    for k in range(4):
        y = 520 + k * 34
        p.line([(366 + k * 2, y), (414 + k * 3, y + 4)], c["stripe"], 9)
    p.poly([(384, 668), (428, 660), (432, 690), (388, 698)], c["towel"], OL, 5)
    for fx in range(392, 432, 9):
        p.line([(fx, 696), (fx, 712)], OL, 3)


def sonny_tray(p: Pen):
    c = SONNY
    # forearms reaching to the moo-ping tray
    p.ellipse(150, 690, 30, 26, SKIN)
    p.ellipse(450, 690, 30, 26, SKIN)
    # the grill: charcoal box with glowing coals, holding the moo-ping tray
    p.rrect(150, 708, 450, 790, 14, "#4A4F5A")
    for k in range(7):
        p.ellipse(180 + k * 40, 760, 14, 9, "#FF7A2F", outline=None)
    p.rrect(140, 690, 460, 724, 10, c["tray"])
    for k in range(5):
        x = 175 + k * 62
        p.line([(x - 30, 702), (x + 30, 702)], c["stick"], 6)
        for j in range(3):
            p.ellipse(x - 14 + j * 14, 698, 10, 12, c["pork"], OL, 3)
    # little heat wiggles
    for k in range(3):
        x = 220 + k * 80
        p.curve((x, 680), (x + 12, 664), (x, 648), "#FFFFFF", 4)


def sonny_hat(p: Pen):
    c = SONNY
    # chin strap (behind, drawn first so hat covers top)
    p.curve((178, 300), (220, 520), (300, 532), c["hat_dark"], 5)
    p.curve((422, 300), (380, 520), (300, 532), c["hat_dark"], 5)
    p.poly([(70, 300), (300, 92), (530, 300), (470, 316), (130, 316)], c["hat"])
    for x in (150, 220, 300, 380, 450):
        p.line([(300, 104), (x, 308)], c["hat_dark"], 4)
    for k in range(9):
        x0 = 128 + k * 40
        p.line([(x0, 262), (x0 + 22, 262)], c["hat_dark"], 6)
    p.ellipse(300, 92, 20, 18, c["hat"], OL, 6)


def sonny_face(p: Pen, face: str):
    c = SONNY
    brows = True
    if face in ("neutral", "talk_closed", "talk_open"):
        dot_eyes(p)
        m = {"neutral": "frown", "talk_closed": "flat", "talk_open": "open"}[face]
    elif face == "smug":
        half_lid_eyes(p, lid=0.5, bags=False)
        m = "smirk"
    elif face == "laugh":
        happy_eyes(p)
        m = "laugh"
        brows = False
    elif face == "shock":
        shock_eyes(p)
        m = "O"
        brows = False
    elif face == "deadpan":
        half_lid_eyes(p, lid=0.62, bags=False)
        m = "flat"
    elif face == "dizzy":
        x_eyes(p)
        m = "wavy"
        brows = False
    else:
        raise KeyError(face)
    # under-eye lines (always: they are part of Sonny's canon)
    for sx in (-1, 1):
        p.arc(300 + sx * 62, 362, 22, 7, 15, 165, c["bag"], 5)
    # angry brows with brow hairs
    if brows:
        raise_r = -18 if face == "smug" else 0
        p.line([(222, 276), (282, 300)], OL, 13)
        p.line([(378, 300 + raise_r), (318, 300)], OL, 13) if raise_r else p.line([(378, 276), (318, 300)], OL, 13)
        for sx in (-1, 1):
            for k in range(3):
                bx = 300 + sx * (40 + k * 16)
                p.line([(bx, 274 + k * 4 - (6 if sx > 0 and raise_r else 0)),
                        (bx + sx * 6, 258 + k * 4 - (6 if sx > 0 and raise_r else 0))], OL, 3)
    else:
        p.arc(240, 282, 26, 10, 200, 340, OL, 8)
        p.arc(360, 282, 26, 10, 200, 340, OL, 8)
    # mouth then the black moustache over it
    mouth(p, m, y=440, w=34)
    p.blob([(300, 398), (334, 388), (372, 400), (382, 420), (350, 418), (300, 412),
            (250, 418), (218, 420), (228, 400), (266, 388)], OL, OL, 3)
    sweat_drop(p)


def draw_sonny(p: Pen, face: str, hide=()):
    sonny_body(p)
    head_base(p)
    sonny_face(p, face)
    if "hat" not in hide:
        sonny_hat(p)
    sonny_tray(p)


# ======================================================================= KIT
KIT = {"hoodie": "#9EE6CF", "hoodie_dark": "#6CC7AE", "phones": "#2E3142", "cup": "#FF6B6B",
       "console": "#3B3F52", "screen": "#7CF0FF", "shorts": "#4C5468", "shoe": "#F4F4F4",
       "bag": "#B7A6E0"}


def kit_hood_back(p: Pen):
    p.ellipse(300, 325, 205, 200, KIT["hoodie"])


def kit_body(p: Pen):
    c = KIT
    p.rrect(228, 850, 292, 960, 16, c["shorts"])
    p.rrect(308, 850, 372, 960, 16, c["shorts"])
    p.rrect(210, 950, 296, 990, 16, c["shoe"])
    p.rrect(304, 950, 390, 990, 16, c["shoe"])
    p.blob([(185, 495), (415, 495), (445, 650), (425, 880), (175, 880), (155, 650)], c["hoodie"])
    p.line([(200, 820), (400, 820)], c["hoodie_dark"], 10)
    p.rrect(236, 700, 364, 790, 26, c["hoodie_dark"], OL, 5)  # kangaroo pocket
    # hood strings
    p.line([(270, 500), (262, 590)], WHITE, 6)
    p.line([(330, 500), (338, 590)], WHITE, 6)
    # plus-sign pin
    p.ellipse(375, 575, 20, 20, WHITE, OL, 4)
    p.rrect(369, 562, 381, 588, 2, "#FF5A6E", outline=None)
    p.rrect(362, 569, 388, 581, 2, "#FF5A6E", outline=None)
    # sleeves to the console
    p.blob([(180, 520), (140, 640), (190, 700), (230, 620)], c["hoodie"])
    p.blob([(420, 520), (460, 640), (410, 700), (370, 620)], c["hoodie"])


def kit_console(p: Pen):
    c = KIT
    p.rrect(176, 650, 424, 760, 28, c["console"])
    p.rrect(234, 668, 366, 742, 8, c["screen"], OL, 5)
    p.ellipse(205, 690, 12, 12, "#FF5A6E", OL, 3)
    p.ellipse(395, 690, 12, 12, "#FFD43B", OL, 3)
    p.rrect(196, 718, 216, 728, 2, OL, outline=None)
    p.rrect(201, 713, 211, 733, 2, OL, outline=None)
    # hands
    p.ellipse(190, 735, 24, 20, SKIN)
    p.ellipse(410, 735, 24, 20, SKIN)
    # keychain hanging from the console
    p.ellipse(424, 770, 9, 9, None, OL, 4)
    p.line([(424, 778), (424, 800)], OL, 3)
    star = [(424 + 16 * math.cos(math.radians(-90 + i * 36)) * (1 if i % 2 == 0 else 0.45),
             812 + 16 * math.sin(math.radians(-90 + i * 36)) * (1 if i % 2 == 0 else 0.45))
            for i in range(10)]
    p.poly(star, "#FFD43B", OL, 3)


def kit_hood_front(p: Pen):
    c = KIT
    # rim of the hood framing the face
    p.arc(300, 330, 185, 182, 150, 390, c["hoodie_dark"], 18)


def kit_headphones(p: Pen):
    c = KIT
    p.arc(300, 330, 200, 205, 190, 350, c["phones"], 22)
    for sx in (-1, 1):
        p.rrect(300 + sx * 205 - 34, 285, 300 + sx * 205 + 34, 395, 22, c["phones"])
        p.rrect(300 + sx * 205 - 18, 305, 300 + sx * 205 + 18, 375, 12, "#55E0B5", outline=None)
    # headset mic boom from his right cup (viewer's left) to the mouth
    p.curve((120, 380), (150, 470), (240, 462), OL, 8)
    p.ellipse(248, 460, 16, 13, c["phones"], OL, 4)


def kit_face(p: Pen, face: str):
    if face in ("neutral", "deadpan", "talk_closed", "talk_open"):
        lid = 0.62 if face == "deadpan" else 0.5
        half_lid_eyes(p, lid=lid, bags=True)
        m = {"neutral": "flat", "deadpan": "flat", "talk_closed": "flat", "talk_open": "talk_small"}[face]
    elif face == "smug":
        half_lid_eyes(p, lid=0.45, bags=True)
        m = "smirk"
    elif face == "laugh":
        happy_eyes(p)
        for sx in (-1, 1):
            p.arc(300 + sx * 62, 372, 20, 8, 20, 160, KIT["bag"], 5)
        m = "laugh"
    elif face == "shock":
        shock_eyes(p)
        m = "O"
    elif face == "dizzy":
        x_eyes(p)
        m = "wavy"
    else:
        raise KeyError(face)
    mouth(p, m, y=440, w=30)
    # tired brows
    if face not in ("shock", "laugh"):
        p.line([(230, 290), (286, 296)], OL, 7)
        p.line([(370, 290), (314, 296)], OL, 7)


def draw_kit(p: Pen, face: str, hide=()):
    kit_hood_back(p)
    kit_body(p)
    head_base(p)
    kit_face(p, face)
    kit_hood_front(p)
    if "headphones" not in hide:
        kit_headphones(p)
    kit_console(p)


# ===================================================================== POPPY
POPPY = {"hat": "#FFD43B", "hat_dark": "#E0B21C", "flower": "#FF6FAE", "hoodie": "#FF8FB8",
         "hoodie_dark": "#F06C9C", "star": "#FFE066", "hair": "#3A2A26", "skirt": "#6FA8FF",
         "tea": "#C89A6A", "pearl": "#2B1D18", "cup": "#FFFFFF"}


def poppy_body(p: Pen):
    c = POPPY
    p.rrect(238, 860, 290, 960, 16, SKIN)
    p.rrect(310, 860, 362, 960, 16, SKIN)
    p.rrect(222, 950, 296, 990, 16, "#FF6FAE")
    p.rrect(304, 950, 378, 990, 16, "#FF6FAE")
    p.poly([(200, 800), (400, 800), (425, 885), (175, 885)], c["skirt"])
    p.blob([(190, 495), (410, 495), (435, 640), (415, 830), (185, 830), (165, 640)], c["hoodie"])
    star = [(300 + 52 * math.cos(math.radians(-90 + i * 36)) * (1 if i % 2 == 0 else 0.45),
             640 + 52 * math.sin(math.radians(-90 + i * 36)) * (1 if i % 2 == 0 else 0.45))
            for i in range(10)]
    p.poly(star, c["star"], OL, 5)
    # left arm down + hand, right arm holding the bubble tea
    p.blob([(185, 515), (140, 640), (165, 740), (205, 640)], c["hoodie"])
    p.ellipse(160, 752, 22, 20, SKIN)
    p.blob([(415, 515), (470, 600), (450, 650), (395, 600)], c["hoodie"])


def poppy_tea(p: Pen):
    c = POPPY
    p.line([(470, 470), (492, 380)], "#FF5A6E", 10)
    p.poly([(430, 480), (510, 480), (498, 640), (442, 640)], (255, 255, 255, 210))
    p.poly([(434, 530), (506, 530), (498, 636), (442, 636)], c["tea"], outline=None)
    for k in range(7):
        p.ellipse(450 + (k % 4) * 14, 600 + (k // 4) * 18, 7, 7, c["pearl"], outline=None)
    p.rrect(424, 472, 516, 490, 6, "#FFFFFF")
    p.ellipse(452, 608, 22, 20, SKIN)


def poppy_hair(p: Pen):
    c = POPPY
    p.blob([(140, 300), (300, 230), (460, 300), (470, 440), (420, 450), (420, 330),
            (180, 330), (180, 450), (130, 440)], c["hair"])


def poppy_hat(p: Pen):
    c = POPPY
    p.blob([(100, 285), (500, 285), (470, 315), (130, 315)], c["hat_dark"])
    p.blob([(165, 290), (190, 170), (300, 140), (410, 170), (435, 290)], c["hat"])
    p.line([(175, 262), (425, 262)], c["hat_dark"], 10)
    # pink flower
    for k in range(5):
        a = math.radians(k * 72)
        p.ellipse(410 + 24 * math.cos(a), 230 + 24 * math.sin(a), 18, 18, c["flower"], OL, 4)
    p.ellipse(410, 230, 12, 12, "#FFE066", OL, 4)


def poppy_face(p: Pen, face: str):
    if face in ("neutral", "talk_closed", "talk_open"):
        shock_eyes_small = False
        for sx in (-1, 1):
            cx = 300 + sx * 62
            p.ellipse(cx, 345, 20, 24, OL, outline=None)
            p.ellipse(cx - 7, 336, 8, 8, WHITE, outline=None)
            p.ellipse(cx + 6, 354, 4, 4, WHITE, outline=None)
        m = {"neutral": "smile", "talk_closed": "smile", "talk_open": "open"}[face]
    elif face == "smug":
        half_lid_eyes(p, lid=0.48, bags=False)
        m = "smirk"
    elif face == "laugh":
        happy_eyes(p, y=345)
        m = "laugh"
    elif face == "shock":
        shock_eyes(p, y=340)
        m = "O"
    elif face == "deadpan":
        half_lid_eyes(p, lid=0.6, bags=False)
        m = "flat"
    elif face == "dizzy":
        x_eyes(p, y=345)
        m = "wavy"
    else:
        raise KeyError(face)
    # lashes
    for sx in (-1, 1):
        p.line([(300 + sx * 82, 322), (300 + sx * 96, 312)], OL, 5)
    cheeks(p)
    mouth(p, m, y=438, w=30)


def draw_poppy(p: Pen, face: str, hide=()):
    poppy_hair(p)
    poppy_body(p)
    head_base(p)
    poppy_face(p, face)
    if "hat" not in hide:
        poppy_hat(p)
    poppy_tea(p)


# ================================================================ BOSS BENNY
BENNY = {"suit": "#6B3FA0", "suit_dark": "#4E2C7A", "stripe": "#9A7BD0", "gold": "#F2C230",
         "gold_dark": "#B88A10", "shirt": "#FFFFFF", "hair": "#1E1B2A", "cash": "#7BD389",
         "cash_dark": "#3F9E58", "shades": "#15151F"}


def benny_body(p: Pen):
    c = BENNY
    p.rrect(225, 850, 292, 962, 16, c["suit_dark"])
    p.rrect(308, 850, 375, 962, 16, c["suit_dark"])
    p.rrect(205, 950, 298, 990, 16, "#2A2433")
    p.rrect(302, 950, 395, 990, 16, "#2A2433")
    p.blob([(180, 495), (420, 495), (450, 650), (430, 880), (170, 880), (150, 650)], c["suit"])
    for x in range(190, 420, 26):  # pinstripes
        p.line([(x, 520), (x + 4, 860)], c["stripe"], 3)
    # shirt V + gold tie
    p.poly([(250, 495), (350, 495), (300, 600)], c["shirt"])
    p.poly([(290, 510), (310, 510), (322, 640), (300, 668), (278, 640)], c["gold"])
    # lapels
    p.poly([(250, 495), (300, 610), (262, 640), (215, 520)], c["suit_dark"])
    p.poly([(350, 495), (300, 610), (338, 640), (385, 520)], c["suit_dark"])
    # gold chain
    for k in range(9):
        t = k / 8
        x = 238 + t * 124
        y = 520 + 60 * math.sin(math.pi * t)
        p.ellipse(x, y, 9, 7, c["gold"], OL, 3)
    p.ellipse(300, 592, 16, 16, c["gold"], OL, 4)
    p.line([(292, 592), (308, 592)], c["gold_dark"], 4)
    # arms
    p.blob([(178, 515), (130, 650), (170, 730), (215, 620)], c["suit"])
    p.ellipse(162, 742, 22, 20, SKIN)
    p.blob([(422, 515), (480, 600), (455, 650), (400, 600)], c["suit"])


def benny_cash(p: Pen):
    c = BENNY
    for k in range(5):
        a = -60 + k * 22
        r = math.radians(a)
        cx, cy = 470, 560
        dx, dy = math.sin(r), -math.cos(r)
        px, py = math.cos(r), math.sin(r)
        L, Wd = 110, 26
        pts = [(cx - px * Wd, cy - py * Wd), (cx + px * Wd, cy + py * Wd),
               (cx + px * Wd + dx * L, cy + py * Wd + dy * L), (cx - px * Wd + dx * L, cy - py * Wd + dy * L)]
        p.poly(pts, c["cash"], OL, 4)
        p.ellipse(cx + dx * L * 0.6, cy + dy * L * 0.6, 10, 10, c["cash_dark"], outline=None)
    p.ellipse(470, 575, 24, 22, SKIN)


def benny_hair(p: Pen):
    # bald, shiny head with Benny's single signature curl on top (reference art)
    p.curve((300, 166), (290, 120), (318, 104), OL, 7)
    p.curve((318, 104), (346, 100), (340, 128), OL, 7)
    p.arc(200, 250, 26, 18, 200, 260, (255, 255, 255, 255), 0) if False else None
    p.line([(186, 410), (196, 404)], (200, 200, 210, 255), 4)
    p.line([(184, 424), (198, 420)], (200, 200, 210, 255), 4)


def benny_shades(p: Pen):
    c = BENNY
    p.line([(160, 318), (440, 318)], OL, 8)
    for sx in (-1, 1):
        cx = 300 + sx * 66
        p.rrect(cx - 54, 300, cx + 54, 350, 12, c["shades"], OL, 5)
        p.line([(cx - 34, 314), (cx - 6, 312)], (255, 255, 255, 200), 5)
    p.rrect(286, 312, 314, 322, 4, c["shades"], outline=None)


def benny_face(p: Pen, face: str, shades=True):
    eye_kind = None
    if face in ("neutral", "talk_closed", "talk_open"):
        m = {"neutral": "smirk", "talk_closed": "smirk", "talk_open": "open"}[face]
    elif face == "smug":
        m = "smirk"
    elif face == "laugh":
        m = "laugh"
    elif face == "shock":
        m = "O"
        eye_kind = "shock"
    elif face == "deadpan":
        m = "flat"
    elif face == "dizzy":
        m = "wavy"
        eye_kind = "x"
    else:
        raise KeyError(face)
    if not shades or eye_kind:
        if eye_kind == "x":
            x_eyes(p)
        elif eye_kind == "shock":
            shock_eyes(p)
        else:
            half_lid_eyes(p, lid=0.4, bags=False)
    mouth(p, m, y=440, w=34)
    # gold tooth: always visible in the smirk / grin
    if m in ("smirk", "laugh", "open"):
        p.rrect(318, 432, 334, 452, 3, BENNY["gold"], OL, 3)
    # sideburn-ish brows above the shades
    p.line([(220, 286), (282, 296)], OL, 9)
    p.line([(380, 280 if face == "smug" else 286), (318, 296)], OL, 9)


def draw_benny(p: Pen, face: str, hide=()):
    benny_body(p)
    head_base(p)
    shades = "shades" not in hide and face not in ("shock", "dizzy")
    benny_face(p, face, shades=shades)
    benny_hair(p)
    if shades:
        benny_shades(p)
    benny_cash(p)


# ----------------------------------------------------- loose props (fly gags)
def prop_sonny_hat(p: Pen):
    p.poly([(70, 300), (300, 92), (530, 300), (470, 316), (130, 316)], SONNY["hat"])
    for x in (150, 220, 300, 380, 450):
        p.line([(300, 104), (x, 308)], SONNY["hat_dark"], 4)
    for k in range(9):
        x0 = 128 + k * 40
        p.line([(x0, 262), (x0 + 22, 262)], SONNY["hat_dark"], 6)
    p.ellipse(300, 92, 20, 18, SONNY["hat"], OL, 6)


def prop_kit_headphones(p: Pen):
    kit_headphones(p)


def prop_poppy_hat(p: Pen):
    poppy_hat(p)


def prop_benny_shades(p: Pen):
    benny_shades(p)


DRAWERS = {"somchai": draw_sonny, "kit": draw_kit, "ploy": draw_poppy, "boss_nui": draw_benny}
PROPS = {"sonny_hat": prop_sonny_hat, "kit_headphones": prop_kit_headphones,
         "poppy_hat": prop_poppy_hat, "benny_shades": prop_benny_shades}
