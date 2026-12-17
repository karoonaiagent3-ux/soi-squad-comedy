#!/usr/bin/env python3
"""Render a contact sheet of every character x face (AGENT.md: compare before/after)."""
import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from soi_squad import KIT_SPEC, SPEC_VERSION, render_character  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="kit_contact_sheet.png")
    ap.add_argument("--height", type=int, default=360)
    a = ap.parse_args()
    chars = list(KIT_SPEC["characters"])
    faces = max((KIT_SPEC["characters"][c]["faces"] for c in chars), key=len)
    cw, ch = int(a.height * 0.6), a.height
    sheet = Image.new("RGB", (cw * len(faces) + 40, (ch + 40) * len(chars) + 60), "#2B2F45")
    d = ImageDraw.Draw(sheet)
    d.text((20, 15), f"soi-squad-kit v{SPEC_VERSION}", fill="white")
    for r, c in enumerate(chars):
        y = 60 + r * (ch + 40)
        d.text((20, y - 16), KIT_SPEC["characters"][c]["display_name"], fill="#C6FF3D")
        for i, f in enumerate(faces):
            if f not in KIT_SPEC["characters"][c]["faces"]:
                continue
            im = render_character(c, f, ch)
            sheet.paste(im, (20 + i * cw, y), im)
            d.text((24 + i * cw, y + ch - 12), f, fill="white")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(a.out)
    print(a.out)


if __name__ == "__main__":
    main()
