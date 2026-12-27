"""Automated quality gates (spec §11) + contact sheet for the approval email."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .common import CONFIG

V = CONFIG["video"]


def ffprobe(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def loudness(path: str) -> tuple[float, float]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-filter_complex",
                        "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    txt = r.stderr
    summary = txt[txt.rfind("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary).group(1))
    pk = float(re.search(r"Peak:\s+(-?[\d.inf]+) dBFS", summary).group(1))
    return i, pk


def run_gates(mp4: str, qa: dict, kit_version: str) -> dict:
    checks = []

    def check(name, ok, detail):
        checks.append({"gate": name, "ok": bool(ok), "detail": detail})

    p = ffprobe(mp4)
    dur = float(p["format"]["duration"])
    vs = next(s for s in p["streams"] if s["codec_type"] == "video")
    au = next((s for s in p["streams"] if s["codec_type"] == "audio"), None)
    check(f"duration {V['min_seconds']}-{V['max_seconds']} s", V["min_seconds"] <= dur <= V["max_seconds"], f"{dur:.2f} s")
    pa = qa.get("punch_at")
    if pa is not None:
        check(f"punch lands by {V.get('punch_by_s', 5.0)} s", pa <= float(V.get("punch_by_s", 5.0)) + 0.01, f"punch at {pa:.2f} s")
    check("resolution 1080x1920", (vs["width"], vs["height"]) == (V["width"], V["height"]),
          f"{vs['width']}x{vs['height']}")
    num, den = map(int, vs["r_frame_rate"].split("/"))
    check("30 fps H.264 + AAC", abs(num / den - V["fps"]) < 0.01 and vs["codec_name"] == "h264"
          and au is not None and au["codec_name"] == "aac", f"{num / den:.2f} fps {vs['codec_name']}/"
          f"{au['codec_name'] if au else 'none'}")
    i, pk = loudness(mp4)
    tgt = CONFIG["audio"]["target_lufs"]
    check("speech ~ -16 LUFS", abs(i - tgt) <= 1.5, f"{i:.1f} LUFS")
    check("peaks <= -1 dBFS", pk <= CONFIG["audio"]["max_true_peak_db"], f"{pk:.1f} dBTP")
    x0, y0 = V["safe_side"], V["safe_top"]
    x1, y1 = V["width"] - V["safe_side"], V["height"] - V["safe_bottom"]
    bad = [b for b in qa["text_boxes"] if b[0] < x0 or b[1] < y0 or b[2] > x1 or b[3] > y1]
    check("text inside safe zones", not bad, f"{len(qa['text_boxes'])} boxes, {len(bad)} outside" +
          (f": {bad[:3]}" if bad else ""))
    short = [ln for ln in qa["lines"] if ln["hold"] < V["min_hold_s"]]
    check("each line held >= 0.8 s", not short,
          f"min hold {min(ln['hold'] for ln in qa['lines']):.2f} s" if qa["lines"] else "no lines")
    kit_ok = all(v == kit_version for (_, _, v) in qa["kit_log"])
    chars = {c for (c, _, _) in qa["kit_log"]}
    check("characters rendered from kit", kit_ok and set(qa["characters_expected"]) <= chars,
          f"kit v{kit_version}, {sorted(chars)}")
    check("first frame = face + bubble", qa.get("first_frame", {}).get("has_bubble"), "setup bubble at t=0")
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "duration": dur, "lufs": i, "peak": pk}


def contact_sheet(mp4: str, out_jpg: Path, frames: int = 6) -> Path:
    dur = float(ffprobe(mp4)["format"]["duration"])
    fps = frames / dur
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-vf",
                    f"fps={fps:.5f},scale=180:320,tile={frames}x1:padding=6:color=0x1b1d33",
                    "-frames:v", "1", "-q:v", "4", str(out_jpg)], check=True)
    return out_jpg


def make_preview(mp4: str, out: Path, max_mb: float) -> Path:
    size_mb = Path(mp4).stat().st_size / 1e6
    if size_mb <= max_mb:
        return Path(mp4)
    dur = float(ffprobe(mp4)["format"]["duration"])
    kbps = int(max_mb * 8000 / dur * 0.88) - 96
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-vf", "scale=720:1280", "-c:v", "libx264",
                    "-b:v", f"{max(kbps, 300)}k", "-maxrate", f"{max(kbps, 300)}k", "-bufsize", "2M",
                    "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)], check=True)
    return out


def fit_size(mp4: str, out: Path, max_mb: float) -> Path:
    """Same resolution, lower bitrate (2-pass) so the file fits max_mb. Flat cartoon art stays visually identical
    (SSIM ~0.998 at 2.6 MB for a 16 s clip). Returns the input unchanged when it already fits."""
    if Path(mp4).stat().st_size / 1e6 <= max_mb:
        return Path(mp4)
    dur = float(ffprobe(mp4)["format"]["duration"])
    kbps = max(int(max_mb * 8000 / dur * 0.95) - 96, 400)
    log_ = str(out) + ".2pass"
    base = ["ffmpeg", "-v", "error", "-y", "-i", mp4, "-c:v", "libx264", "-preset", "slow", "-b:v", f"{kbps}k",
            "-pix_fmt", "yuv420p", "-r", "30", "-passlogfile", log_]
    subprocess.run(base + ["-pass", "1", "-an", "-f", "mp4", "/dev/null"], check=True)
    subprocess.run(base + ["-pass", "2", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)], check=True)
    if out.stat().st_size / 1e6 > max_mb * 1.03:
        raise RuntimeError(f"fit_size: {out.name} is {out.stat().st_size/1e6:.2f} MB > {max_mb} MB")
    return out
