"""Rig: turns the kit's parts into RGBA sprites. The only way to draw a character."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

from . import paper, parts

KIT_DIR = Path(__file__).resolve().parent.parent
KIT_SPEC = json.loads((KIT_DIR / "spec.json").read_text())
SPEC_VERSION = KIT_SPEC["spec_version"]
UNITS_W = KIT_SPEC["units"]["width"]
UNITS_H = KIT_SPEC["units"]["height"]
STYLE = KIT_SPEC.get("style", "outline")  # "paper" = paper-craft look (paper.py)
SS = 2  # super-sampling for smooth outlines

# every sprite rendered in this process is logged here (QA "rendered from the kit")
RENDER_LOG: list[dict] = []


def display_name(key: str) -> str:
    return KIT_SPEC["characters"][key]["display_name"]


def voice_for(key: str) -> dict:
    return KIT_SPEC["characters"][key]["voice"]


@lru_cache(maxsize=256)
def _render(key: str, face: str, height_px: int, hide: tuple) -> Image.Image:
    spec = KIT_SPEC["characters"].get(key)
    if spec is None:
        raise KeyError(f"character {key!r} is not in the kit spec")
    if face not in spec["faces"]:
        raise KeyError(f"face {face!r} is not registered for {key} in spec.json")
    scale = height_px / UNITS_H
    W, H = int(UNITS_W * scale * SS), int(UNITS_H * scale * SS)
    if STYLE == "paper":
        img = paper.render(paper.DRAWERS[key](face, hide=hide), W, H, scale * SS)
        return img.resize((W // SS, H // SS), Image.LANCZOS)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pen = parts.Pen(ImageDraw.Draw(img), scale * SS, outline_w=KIT_SPEC["outline"]["width"])
    parts.DRAWERS[key](pen, face, hide=hide)
    return img.resize((W // SS, H // SS), Image.LANCZOS)


def render_character(key: str, face: str = "neutral", height_px: int = 900, hide=()) -> Image.Image:
    img = _render(key, face, int(height_px), tuple(sorted(hide)))
    RENDER_LOG.append({"character": key, "face": face, "spec_version": SPEC_VERSION})
    return img


@lru_cache(maxsize=32)
def render_prop(prop: str, height_px: int = 900) -> Image.Image:
    scale = height_px / UNITS_H
    W, H = int(UNITS_W * scale * SS), int(UNITS_H * scale * SS)
    if STYLE == "paper":
        img = paper.render(paper.PROPS[prop](), W, H, scale * SS)
    else:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        pen = parts.Pen(ImageDraw.Draw(img), scale * SS, outline_w=KIT_SPEC["outline"]["width"])
        parts.PROPS[prop](pen)
    img = img.resize((W // SS, H // SS), Image.LANCZOS)
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else img
