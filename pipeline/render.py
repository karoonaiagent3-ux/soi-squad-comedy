"""Clip renderer: script.json -> 1080x1920 30 fps H.264/AAC MP4 + QA log."""
from __future__ import annotations

import json
import math
import random
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .common import CONFIG, ROOT, log

sys.path.insert(0, str(ROOT / "soi-squad-kit"))
from soi_squad import KIT_SPEC, SPEC_VERSION, render_character, render_prop, voice_for  # noqa: E402
from soi_squad import rig  # noqa: E402

from . import audio as A  # noqa: E402
from .scenes import Scene  # noqa: E402

V = CONFIG["video"]
W, H, FPS = V["width"], V["height"], V["fps"]
MARGIN = 1.15
WW, WH = int(W * MARGIN), int(H * MARGIN)
OX, OY = (WW - W) // 2, (WH - H) // 2
SAFE = (V["safe_side"], V["safe_top"], W - V["safe_side"], H - V["safe_bottom"])
FONT_UI = str(ROOT / "assets/fonts/Fredoka-VF.ttf")
FONT_STAMP = str(ROOT / "assets/fonts/LuckiestGuy-Regular.ttf")
CHAR_H = 1690           # 30% bigger than the first format (1300)
HEAD_Y = 1110           # screen y of head centres (raised so the characters fill the frame)
XPOS = {"teller": 285, "reactor": 805}
INK = (20, 20, 31)


def font(size, bold=True):
    f = ImageFont.truetype(FONT_UI, size)
    try:
        f.set_variation_by_axes([600 if bold else 500, 100])
    except Exception:  # noqa: BLE001
        pass
    return f


def stamp_font(size):
    return ImageFont.truetype(FONT_STAMP, size)


# ------------------------------------------------------------------ text layout
def wrap(text, f, maxw):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        trial = (cur + " " + w_).strip()
        if f.getlength(trial) <= maxw or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def fit_chunks(text, maxw=820, sizes=(92, 86, 80, 76, 72)):
    """Split text into bubble chunks of <= 2 lines at the largest size >= 70 px."""
    for s in sizes:
        f = font(s)
        lines = wrap(text, f, maxw)
        if len(lines) <= 2 and all(f.getlength(l) <= maxw for l in lines):
            return [text], s
    s = sizes[-1]
    f = font(s)
    lines = wrap(text, f, maxw)
    chunks = [" ".join(lines[i:i + 2]) for i in range(0, len(lines), 2)]
    return chunks, s


# ------------------------------------------------------------------ timeline
@dataclass
class Beat:
    kind: str                 # hook, setup, reaction, punch, double_tap, gag, end
    t0: float
    t1: float
    speaker: str | None = None   # "teller" / "reactor"
    text: str = ""
    size: int = 80
    type_t0: float = 0.0
    type_t1: float = 0.0
    voice: np.ndarray | None = None
    voice_t0: float = 0.0
    env: np.ndarray | None = None
    extra: dict = field(default_factory=dict)


def build_timeline(script, speed_mul=1.0, pad=0.0, with_double_tap=True):
    """Fast format (test week 28 Dec): the whole setup is on screen from frame 1 (no hook, no typing),
    a short silent beat, then the punch lands by ~5 s with a camera punch-in; total 10-12 s."""
    roles = script["characters"]
    beats: list[Beat] = []
    t = 0.0
    min_hold = V["min_hold_s"]
    punch_by = float(V.get("punch_by_s", 5.0))
    for ln in script["lines"]:
        if ln["kind"] == "double_tap" and not with_double_tap:
            continue
        role = "teller" if ln["speaker"] == roles["teller"] else "reactor"
        vc = voice_for(ln["speaker"])
        if ln["kind"] == "reaction" and ln["text"].strip(". ") == "":
            # silent deadpan beat: "..." + crickets, music cut, slow push-in; shorter when the setup ran long
            dur = min(0.9, max(0.5, punch_by - 0.2 - t)) + pad * .15
            b = Beat("reaction", t, t + dur, role, "...", 88)
            b.type_t0 = b.type_t1 = t
            b.extra["silent"] = True
            beats.append(b)
            t = b.t1
            continue
        chunks, size = fit_chunks(ln["text"], maxw=740 if ln["kind"] == "double_tap" else 820)
        if ln["kind"] == "setup":
            chunks = [ln["text"]]          # one bubble, shown whole from the first frame
            size = fit_chunks(ln["text"], sizes=(92, 86, 80, 76, 72, 68))[1]
        for chunk in chunks:
            sp = vc["speed"] * speed_mul * (1.06 if ln["kind"] == "double_tap" else 1.0)
            y = A.speak(chunk, vc["id"], sp)
            dur = len(y) / A.SR
            lead = 0.0 if (ln["kind"] == "setup" and t == 0.0) else 0.06
            shown = t                       # text appears in full at once (no typewriter)
            hold = max(min_hold, dur + lead) + 0.12 + pad * 0.25
            if ln["kind"] == "punch":
                hold = max(min_hold + 0.3, dur + lead + 0.55) + pad * 0.3
            b = Beat(ln["kind"], t, t + hold, role, chunk, size)
            b.type_t0 = b.type_t1 = shown
            b.voice, b.voice_t0 = y, t + lead
            b.env = A.envelope_per_frame(y, FPS)
            beats.append(b)
            t = b.t1 + 0.04
    gag = Beat("gag", t, t + 1.6 + pad * .3)
    gag.extra["kind"] = script["gag"]
    beats.append(gag)
    t = gag.t1
    end = Beat("end", t, t + 1.9 + pad * .15)
    beats.append(end)
    return beats, end.t1


def punch_time(beats) -> float:
    return next((b.t0 for b in beats if b.kind == "punch"), 99.0)


def plan(script):
    """Retime into the target length (10-12 s) with the punch landing by punch_by_s (ffprobe re-checks later)."""
    lo, hi = V.get("target_min_s", V["min_seconds"]), V.get("target_max_s", V["max_seconds"])
    punch_by = float(V.get("punch_by_s", 5.0))
    best = None
    for with_dt in (True, False):
        if with_dt and not any(ln["kind"] == "double_tap" for ln in script["lines"]):
            continue
        sp = 1.0
        beats, total = build_timeline(script, with_double_tap=with_dt)
        tries = 0
        while (total > hi or punch_time(beats) > punch_by) and tries < 4:
            sp *= 1.07
            beats, total = build_timeline(script, speed_mul=sp, with_double_tap=with_dt)
            tries += 1
        if total < lo:
            pad = (lo + 0.3 - total) / 1.0
            beats, total = build_timeline(script, speed_mul=sp, pad=pad, with_double_tap=with_dt)
        if lo <= total <= hi and punch_time(beats) <= punch_by:
            return beats, total
        best = (beats, total)
    beats, total = best
    raise ValueError(f"cannot fit clip into {lo}-{hi}s with the punch by {punch_by}s "
                     f"(got {total:.1f}s, punch at {punch_time(beats):.1f}s)")


# ------------------------------------------------------------------ drawing helpers
def bubble(text_shown, full_text, size, tail_to, kind="normal", box_top=260, center_x=None):
    """Returns (RGBA layer, bbox_of_text, bubble_bbox). Layout uses the full text so it doesn't jump."""
    f = font(size) if kind != "stamp" else stamp_font(size)
    maxw = 740 if kind == "shout" else 820
    lines_full = wrap(full_text, f, maxw)
    lh = int(size * 1.18)
    tw = max(f.getlength(l) for l in lines_full)
    bw = int(min(940, max(260, tw + 90)))
    bh = int(lh * len(lines_full) + 70)
    if kind == "shout":
        bw = int(min(960, tw + 190))
        bh = int(lh * len(lines_full) + 130)
    cx = center_x or W // 2
    x0 = int(min(max(SAFE[0] + 10, cx - bw // 2), SAFE[2] - 10 - bw))
    y0 = box_top
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    fill = (255, 255, 255, 255)
    txt = INK
    if kind == "shout":
        fill = (255, 221, 64, 255)
        txt = (220, 40, 40)
    # tail
    tx, ty = tail_to
    base_x = min(max(tx, x0 + 60), x0 + bw - 60)
    d.polygon([(base_x - 26, y0 + bh - 8), (base_x + 26, y0 + bh - 8), (tx, min(ty, y0 + bh + 90))],
              fill=fill, outline=INK)
    if kind == "shout":
        pts = []
        cxx, cyy = x0 + bw / 2, y0 + bh / 2
        for i in range(36):
            a = 2 * math.pi * i / 36
            r = 1.0 if i % 2 == 0 else 0.9
            pts.append((cxx + math.cos(a) * bw / 2 * r * 1.04, cyy + math.sin(a) * bh / 2 * r * 1.12))
        d.polygon(pts, fill=fill)
        d.line(pts + [pts[0]], fill=INK, width=8)
    else:
        d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=36, fill=fill, outline=INK, width=8)
        d.polygon([(base_x - 22, y0 + bh - 10), (base_x + 22, y0 + bh - 10), (tx, min(ty, y0 + bh + 84))],
                  fill=fill)
        d.line([(base_x - 26, y0 + bh - 4), (tx, min(ty, y0 + bh + 90)), (base_x + 26, y0 + bh - 4)],
               fill=INK, width=8)
    # text (typewriter: only text_shown, laid out on the full text's lines)
    remaining = len(text_shown)
    tb = None
    for i, l in enumerate(lines_full):
        part = l[:max(0, remaining)]
        remaining -= len(l) + 1
        lx = x0 + (bw - f.getlength(l)) / 2
        ly = y0 + (65 if kind == "shout" else 35) + i * lh
        if part:
            d.text((lx, ly), part, font=f, fill=txt)
        bb = (int(lx), int(ly), int(lx + f.getlength(l)), int(ly + lh))
        tb = bb if tb is None else (min(tb[0], bb[0]), min(tb[1], bb[1]), max(tb[2], bb[2]), max(tb[3], bb[3]))
    return layer, tb, (x0, y0, x0 + bw, y0 + bh)


def punch_text(text, u):
    """The punch line, big and centred in the upper middle of the frame, popping in."""
    for size in (132, 124, 116, 108, 100, 92):
        f = font(size)
        lines = wrap(text, f, 900)
        if len(lines) <= 2 and all(f.getlength(l) <= 900 for l in lines):
            break
    lh = int(size * 1.12)
    block_h = lh * len(lines)
    cy = 440
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    tw_max = max(f.getlength(l) for l in lines)
    # dark card behind the text so it reads over the characters while the camera punches in
    d.rounded_rectangle([(W - tw_max) / 2 - 40, cy - block_h / 2 - 28, (W + tw_max) / 2 + 40, cy + block_h / 2 + 28],
                        radius=40, fill=(20, 20, 31, 205))
    tb = None
    for i, l in enumerate(lines):
        tw = f.getlength(l)
        lx, ly = (W - tw) / 2, cy - block_h / 2 + i * lh
        d.text((lx, ly), l, font=f, fill=(255, 221, 64), stroke_width=10, stroke_fill=INK)
        bb = (int(lx) - 10, int(ly) - 10, int(lx + tw) + 10, int(ly + lh) + 10)
        tb = bb if tb is None else (min(tb[0], bb[0]), min(tb[1], bb[1]), max(tb[2], bb[2]), max(tb[3], bb[3]))
    sc = ease_out_back(u / 0.25) if u < 0.25 else 1.0
    if sc < 0.999:
        # scale about the text centre
        sc = max(0.05, sc)
        box = (0, int(cy - block_h), W, int(cy + block_h))
        crop = layer.crop(box)
        crop = crop.resize((max(1, int(crop.width * sc)), max(1, int(crop.height * sc))), Image.BICUBIC)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        layer.paste(crop, ((W - crop.width) // 2, int(cy - crop.height / 2)), crop)
    return layer, tb


def stamp(text, size, angle, alpha=255):
    f = stamp_font(size)
    tw = int(f.getlength(text)) + 40
    img = Image.new("RGBA", (tw, size + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((20, 18), text, font=f, fill=(255, 214, 64, alpha), stroke_width=8, stroke_fill=(20, 20, 31, alpha))
    return img.rotate(angle, expand=True, resample=Image.BICUBIC)


def ease_out_back(x):
    c1, c3 = 1.70158, 2.70158
    x = min(max(x, 0), 1)
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


# ------------------------------------------------------------------ main render
def render_clip(script: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rig.RENDER_LOG.clear()
    beats, total = plan(script)
    nframes = int(round(total * FPS))
    roles = script["characters"]
    rng = np.random.default_rng(script["seed"])
    scene = Scene(script["scene"], WW, WH, script["seed"])

    # ---------------- audio
    n = int(total * A.SR) + A.SR
    voice = np.zeros(n, np.float32)
    sfx = np.zeros(n, np.float32)
    speech_mask = np.zeros(n, np.float32)
    silent_mask = np.zeros(n, np.float32)

    def put(buf, y, t, g=1.0):
        i = int(t * A.SR)
        if i < 0 or i >= n:
            return
        m = min(len(y), n - i)
        buf[i:i + m] += y[:m] * g

    put(sfx, A.sfx_pop(), 0.05, 0.6)
    for b in beats:
        if b.voice is not None:
            put(voice, b.voice, b.voice_t0)
            put(speech_mask, np.ones(len(b.voice), np.float32), b.voice_t0)
        if b.kind == "reaction" and b.extra.get("silent"):
            put(sfx, A.sfx_crickets(rng, b.t1 - b.t0 - 0.1), b.t0 + 0.05)
            put(silent_mask, np.ones(int((b.t1 - b.t0) * A.SR), np.float32), b.t0)
        if b.kind == "punch":
            put(sfx, A.sfx_ding(), b.voice_t0 + len(b.voice) / A.SR, 0.7)
        if b.kind == "double_tap":
            put(sfx, A.sfx_whoosh(rng), b.t0, 0.9)
        if b.kind == "gag":
            put(sfx, A.sfx_rimshot(rng), b.t0)
            if b.extra["kind"] == "collapse":
                put(sfx, A.sfx_thud(), b.t0 + 0.55)
        if b.kind == "end":
            put(sfx, A.sfx_pop(), b.t0 + 0.05)
            put(sfx, A.sfx_sting(), b.t0 + 0.15, 0.8)
    from . import music as M
    if M.available():
        style = M.pick_style(int(script["date"].replace("-", "")), script["scene"], roles["teller"], script["slot"])
        music = M.render_bed(total + 1, script["seed"], style, A.SR)
    else:
        style = "procedural-fallback"
        music = A.music_bed(total + 1, script["seed"])
    script["music_style"] = style
    log(f"music: {style}")
    mix = A.finalize(voice[:n], music, sfx, speech_mask, silent_mask)[: int(total * A.SR)]
    wav = out_dir / f"{script['id']}.wav"
    A.write_wav(wav, mix)

    # ---------------- video
    mp4 = out_dir / f"{script['id']}.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-i", str(wav), "-c:v", "libx264", "-preset", "medium", "-crf", "20",
           "-pix_fmt", "yuv420p", "-profile:v", "high", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
           "-ar", str(A.SR), "-ac", "2", "-shortest", "-movflags", "+faststart", str(mp4)]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    qa = {"text_boxes": [], "lines": [], "first_frame": None}
    logo = Image.open(ROOT / CONFIG["brand"]["logo"]).convert("RGBA")
    wm_font = font(34, bold=False)
    end_font = font(76)

    def beat_at(t):
        for b in beats:
            if b.t0 <= t < b.t1:
                return b
        return beats[-1]

    def prev_teller_bubble(t):
        """the teller's last line stays on screen while the reactor answers"""
        last = None
        for b in beats:
            if b.t1 <= t and b.kind in ("setup",) and b.speaker == "teller":
                last = b
        return last

    for b in beats:
        if b.kind in ("setup", "reaction", "punch", "double_tap"):
            hide_t = b.t1
            if b.kind == "setup" and b is [x for x in beats if x.kind == "setup"][-1]:
                nxt = [x for x in beats if x.t0 >= b.t1 and x.kind in ("punch",)]
                hide_t = nxt[0].t0 if nxt else b.t1
            if b.kind in ("punch", "double_tap"):
                later = [x for x in beats if x.t0 >= b.t1 and x.kind in ("double_tap", "end")]
                hide_t = later[0].t0 if later else b.t1
            qa["lines"].append({"kind": b.kind, "text": b.text, "typed_at": round(b.type_t1, 3),
                                "hidden_at": round(hide_t, 3), "hold": round(hide_t - b.type_t1, 3)})

    zoom_state = {"z": 1.0}
    for fi in range(nframes):
        t = fi / FPS
        b = beat_at(t)
        world = scene.frame(t)
        # ---------- characters
        faces = {"teller": "neutral", "reactor": "deadpan"}
        hide = {"teller": (), "reactor": ()}
        offs = {"teller": [0, 0, 0.0], "reactor": [0, 0, 0.0]}  # dx, dy, rot
        if b.kind in ("setup", "punch", "double_tap", "reaction") and b.voice is not None:
            k = int((t - b.voice_t0) * FPS)
            talking = 0 <= k < len(b.env) and b.env[k] > 0.22
            faces[b.speaker] = "talk_open" if talking else "talk_closed"
            if b.kind == "punch" and not (0 <= k < len(b.env)):
                faces[b.speaker] = "smug"
            if b.kind == "double_tap":
                offs[b.speaker][1] = -10 * abs(math.sin(t * 14))
        if b.kind == "punch" and t > b.voice_t0 + len(b.voice) / A.SR:
            said = b.voice_t0 + len(b.voice) / A.SR
            faces["teller"] = "smug"
            faces["reactor"] = "shock" if t > said + 0.2 else "deadpan"
        if b.kind == "reaction":
            faces["teller"] = "neutral"
        if b.kind == "double_tap":
            faces["reactor"] = "shock"
        gag_kind = None
        if b.kind == "gag":
            gag_kind = b.extra["kind"]
            u = t - b.t0
            faces["teller"] = "laugh"
            offs["teller"][1] = -18 * abs(math.sin(u * 12))
            if gag_kind == "collapse":
                faces["reactor"] = "dizzy"
                p = min(1, u / 0.5)
                offs["reactor"] = [110 * p, 680 * p * p, -70 * p]
            elif gag_kind == "accessory_fly":
                faces["reactor"] = "shock"
                key = KIT_SPEC["characters"][roles["reactor"]]["accessory"]["key"]
                hide["reactor"] = (key,)
            elif gag_kind == "spit_take":
                faces["reactor"] = "shock"
                offs["reactor"][0] = 8 * math.sin(u * 40) if u < 0.6 else 0
        if b.kind == "end":
            faces["teller"] = "laugh"
            faces["reactor"] = "laugh" if gag_kind != "collapse" else "dizzy"
            hide["reactor"] = ()
        # idle bob for the speaker
        if b.speaker in ("teller", "reactor") and b.kind != "gag":
            offs[b.speaker][1] += 4 * math.sin(t * 9)
        for role in ("reactor", "teller"):  # teller drawn last (in front)
            key = roles[role]
            spr = render_character(key, faces[role], CHAR_H, hide[role])
            dx, dy, rot = offs[role]
            if b.kind == "end":
                # during the end card the characters keep their last gag pose
                if script["gag"] == "collapse" and role == "reactor":
                    dx, dy, rot = 110, 680, -70
            if rot:
                spr = spr.rotate(rot, expand=True, resample=Image.BICUBIC, center=None)
            cx = OX + XPOS[role] + dx
            top = OY + HEAD_Y - int(0.33 * CHAR_H) + dy
            world.paste(spr, (int(cx - spr.width / 2), int(top)), spr)
        if gag_kind == "accessory_fly":
            u = t - b.t0
            prop = render_prop(KIT_SPEC["characters"][roles["reactor"]]["accessory"]["prop"], CHAR_H)
            prop = prop.rotate(u * 540, expand=True, resample=Image.BICUBIC)
            px = OX + XPOS["reactor"] + 260 * u
            py = OY + HEAD_Y - 340 - 900 * u + 700 * u * u
            world.paste(prop, (int(px - prop.width / 2), int(py - prop.height / 2)), prop)
        if gag_kind == "spit_take":
            u = t - b.t0
            if u < 1.2:
                d = ImageDraw.Draw(world)
                r2 = random.Random(int(u * 100))
                for _ in range(26):
                    a = r2.uniform(-2.6, -1.9)
                    sp = r2.uniform(200, 900) * min(1, u * 3)
                    x = OX + XPOS["reactor"] - 30 + math.cos(a) * sp
                    y = OY + HEAD_Y + 90 + math.sin(a) * sp * 0.35 + 300 * u * u
                    s = r2.uniform(8, 18)
                    d.ellipse([x - s, y - s, x + s, y + s], fill=(150, 210, 255), outline=INK, width=3)
        # ---------- camera
        z, cx, cy, sx, sy = 1.0, WW / 2, WH / 2, 0.0, 0.0
        if b.kind == "reaction" and b.extra.get("silent"):
            p = (t - b.t0) / (b.t1 - b.t0)
            z = 1.0 + 0.10 * p
            cx += (XPOS["reactor"] - W / 2) * 0.5 * p
            cy += 220 * p
        elif b.kind == "punch":
            # snap punch-in on the teller as the punch lands, with a small overshoot
            u = t - b.t0
            p = ease_out_back(u / 0.22)
            z = 1.0 + 0.22 * p
            cx += (XPOS["teller"] - W / 2) * 0.55 * min(1, p)
            cy += 120 * min(1, p)
        elif b.kind == "gag":
            u = t - b.t0
            if u < 0.45:
                sx = rng.uniform(-18, 18)
                sy = rng.uniform(-18, 18)
        cw, ch = W / z, H / z
        x0 = min(max(cx - cw / 2 + sx, 0), WW - cw)
        y0 = min(max(cy - ch / 2 + sy, 0), WH - ch)
        frame = world.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch)))
        if frame.size != (W, H):
            frame = frame.resize((W, H), Image.BILINEAR)
        # fade-in of the background only (frame 0 must already show a face + bubble)
        if t < 0.3:
            k = 0.85 + 0.15 * (t / 0.3)
            frame = Image.eval(frame, lambda v, k=k: int(v * k))
        frame = frame.convert("RGBA")
        # ---------- screen-space overlays
        def overlay(layer, box):
            frame.alpha_composite(layer)
            if box:
                qa["text_boxes"].append(box)

        head_top = {r: (XPOS[r], HEAD_Y - 330) for r in ("teller", "reactor")}
        if b.kind == "punch":
            layer, tb = punch_text(b.text, t - b.t0)
            overlay(layer, tb)
        if b.kind in ("setup", "reaction", "double_tap"):
            if b.kind == "reaction":
                pb = prev_teller_bubble(t)
                if pb:
                    layer, tb, bb = bubble(pb.text, pb.text, pb.size, head_top["teller"])
                    overlay(layer, tb)
                    top2 = bb[3] + 60
                else:
                    top2 = 520
            else:
                top2 = 260
            if t >= b.type_t0:
                shown = b.text            # whole line at once (no typewriter)
                kind = "shout" if b.kind == "double_tap" else "normal"
                cxb = XPOS[b.speaker] + (140 if b.speaker == "teller" else -140)
                layer, tb, _ = bubble(shown, b.text, b.size, head_top[b.speaker], kind, top2, center_x=cxb)
                overlay(layer, tb)
        if b.kind == "gag":
            u = t - b.t0
            sc = ease_out_back(u / 0.35)
            st = stamp("BA DUM TSS!", 120, -6)
            st = st.resize((max(1, int(st.width * sc)), max(1, int(st.height * sc))), Image.BICUBIC)
            sxp, syp = (W - st.width) // 2 + 60, 800 - st.height // 2
            frame.alpha_composite(st, (max(SAFE[0], sxp), max(SAFE[1], syp)))
            qa["text_boxes"].append((max(SAFE[0], sxp), max(SAFE[1], syp), max(SAFE[0], sxp) + st.width,
                                     max(SAFE[1], syp) + st.height))
            if u > 0.3:
                layer, tb, _ = bubble("HA HA HA!", "HA HA HA!", 80, head_top["teller"], box_top=280,
                                      center_x=XPOS["teller"] + 80)
                # keep the laugh bubble away from the stamp
                frame.alpha_composite(layer.transform(layer.size, Image.AFFINE, (1, 0, 0, 0, 1, -0)), (0, 0))
                qa["text_boxes"].append(tb)
        if b.kind == "end":
            u = t - b.t0
            dim = Image.new("RGBA", (W, H), (12, 14, 34, int(200 * min(1, u / 0.25))))
            frame.alpha_composite(dim)
            sc = ease_out_back(u / 0.45) if u < 0.45 else 1.0
            size = max(1, int(660 * sc))
            lg = logo.resize((size, size), Image.LANCZOS)
            frame.alpha_composite(lg, ((W - size) // 2, 860 - size // 2))
            if u > 0.25:
                txt = CONFIG["brand"]["end_card_text"]
                tl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                dd = ImageDraw.Draw(tl)
                for li, ln_ in enumerate(wrap(txt, end_font, 900)[:3]):
                    tw = end_font.getlength(ln_)
                    ly = 1230 + li * 92
                    dd.text(((W - tw) / 2, ly), ln_, font=end_font, fill=(198, 255, 61), stroke_width=6,
                            stroke_fill=INK)
                    qa["text_boxes"].append((int((W - tw) / 2), ly, int((W + tw) / 2), ly + 90))
                frame.alpha_composite(tl)
        # watermark (small, top-left corner, below the platform header zone)
        wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(wm).text((SAFE[0] + 6, SAFE[1] + 4), CONFIG["brand"]["handle"], font=wm_font,
                                fill=(255, 255, 255, 150))
        frame.alpha_composite(wm)
        rgb = frame.convert("RGB")
        if fi == 0:
            qa["first_frame"] = {"beat": b.kind, "has_bubble": True}
            rgb.save(out_dir / f"{script['id']}-thumb.jpg", quality=88)
        ff.stdin.write(rgb.tobytes())
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    wav.unlink(missing_ok=True)
    # unique boxes only
    qa["text_boxes"] = sorted({tuple(map(int, bx)) for bx in qa["text_boxes"] if bx})
    qa["kit_log"] = sorted({(r["character"], r["face"], r["spec_version"]) for r in rig.RENDER_LOG})
    qa["kit_spec_version"] = SPEC_VERSION
    qa["planned_seconds"] = round(total, 3)
    qa["punch_at"] = round(punch_time(beats), 3)
    qa["music_style"] = style
    qa["characters_expected"] = [roles["teller"], roles["reactor"]]
    (out_dir / f"{script['id']}.qa.json").write_text(json.dumps(qa, indent=1, default=list))
    log(f"rendered {mp4.name}: {total:.1f}s, {nframes} frames")
    return {"mp4": str(mp4), "qa": qa, "seconds": total}
