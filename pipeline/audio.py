"""Audio: kokoro TTS voices, original procedural music, synthesized SFX, mixing and loudness."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from .common import CONFIG, ROOT, log

SR = CONFIG["audio"]["sample_rate"]
MODEL_DIR = Path(os.environ.get("KOKORO_DIR", ROOT / "models"))


# ------------------------------------------------------------------ TTS
@lru_cache(maxsize=1)
def _kokoro():
    from kokoro_onnx import Kokoro
    onnx = MODEL_DIR / "kokoro-v1.0.onnx"
    voices = MODEL_DIR / "voices-v1.0.bin"
    if not onnx.exists():
        raise FileNotFoundError(f"kokoro model missing at {onnx} (run tools/fetch_models.sh)")
    return Kokoro(str(onnx), str(voices))


def _resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out:
        return x.astype(np.float32)
    n = int(len(x) * sr_out / sr_in)
    t_in = np.linspace(0, 1, len(x), endpoint=False)
    t_out = np.linspace(0, 1, n, endpoint=False)
    return np.interp(t_out, t_in, x).astype(np.float32)


def speak(text: str, voice: str, speed: float = 1.0) -> np.ndarray:
    """Mono float32 at SR. Text is spoken as written ("..." becomes a short hum)."""
    say = text.replace("...", ". ").strip()
    if not any(c.isalnum() for c in say):
        say = "Hmm."
    k = _kokoro()
    samples, sr = k.create(say, voice=voice, speed=speed, lang="en-us")
    y = _resample(np.asarray(samples, dtype=np.float32), sr, SR)
    # trim silence
    a = np.abs(y)
    idx = np.where(a > 0.01)[0]
    if len(idx):
        y = y[max(0, idx[0] - int(0.02 * SR)): idx[-1] + int(0.06 * SR)]
    return y


def envelope_per_frame(y: np.ndarray, fps: int) -> np.ndarray:
    hop = SR // fps
    n = max(1, int(np.ceil(len(y) / hop)))
    out = np.zeros(n, np.float32)
    for i in range(n):
        seg = y[i * hop:(i + 1) * hop]
        out[i] = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
    m = out.max() or 1.0
    return out / m


# ------------------------------------------------------------------ SFX
def _t(sec):
    return np.arange(int(sec * SR)) / SR


def _env(n, a=0.005, r=0.2):
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / max(r, 1e-4))
    return e.astype(np.float32)


def sfx_ding():
    t = _t(1.2)
    y = sum(np.sin(2 * np.pi * f * t) * w for f, w in [(1318.5, 1), (2637, .35), (3951, .15)])
    return (y * _env(len(t), .002, .35) * .5).astype(np.float32)


def sfx_whoosh(rng):
    n = int(0.55 * SR)
    noise = rng.standard_normal(n).astype(np.float32)
    # moving one-pole low-pass for a sweep
    out = np.zeros(n, np.float32)
    acc = 0.0
    for i in range(n):
        a = 0.02 + 0.5 * (i / n)
        acc += a * (noise[i] - acc)
        out[i] = acc
    w = np.sin(np.pi * np.arange(n) / n) ** 2
    return (out * w * 0.9).astype(np.float32)


def sfx_rimshot(rng):
    # ba (tom) - dum (tom) - tss (cymbal)
    def tom(f, d=0.18):
        t = _t(d)
        fr = f * (1 + 0.6 * np.exp(-t * 30))
        return np.sin(2 * np.pi * np.cumsum(fr) / SR) * _env(len(t), .001, .08)

    def snare(d=0.15):
        n = int(d * SR)
        return (rng.standard_normal(n) * 0.6 + np.sin(2 * np.pi * 190 * np.arange(n) / SR)) * _env(n, .001, .05)

    def cym(d=0.9):
        n = int(d * SR)
        x = rng.standard_normal(n)
        x = np.diff(np.concatenate([[0], x]))  # crude high-pass
        return x * _env(n, .001, .28) * 0.5

    out = np.zeros(int(1.4 * SR), np.float32)
    for off, s in [(0.0, tom(180) + 0), (0.16, tom(130)), (0.32, snare()), (0.32, cym())]:
        i = int(off * SR)
        out[i:i + len(s)] += s[: len(out) - i].astype(np.float32)
    return out * 0.8


def sfx_crickets(rng, sec=1.6):
    t = _t(sec)
    chirp = np.sin(2 * np.pi * 4300 * t) * (np.sin(2 * np.pi * 30 * t) > 0.3)
    gate = ((t * 3.2) % 1) < 0.25
    return (chirp * gate * 0.12).astype(np.float32)


def sfx_pop():
    t = _t(0.15)
    f = 600 * np.exp(-t * 18) + 200
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), .001, .05) * .7).astype(np.float32)


def sfx_sting():
    out = np.zeros(int(1.4 * SR), np.float32)
    for k, f in enumerate([523.25, 659.25, 783.99, 1046.5]):
        t = _t(0.9)
        s = (np.sin(2 * np.pi * f * t) + .3 * np.sin(4 * np.pi * f * t)) * _env(len(t), .005, .3) * .3
        i = int(k * 0.09 * SR)
        out[i:i + len(s)] += s[: len(out) - i].astype(np.float32)
    return out


def sfx_thud():
    t = _t(0.35)
    f = 90 * np.exp(-t * 6) + 40
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), .001, .12) * .9).astype(np.float32)


# ------------------------------------------------------------------ music
def music_bed(seconds: float, seed: int) -> np.ndarray:
    """Original, procedurally generated loop: ukulele-ish plucks + bass + soft shaker."""
    rng = np.random.default_rng(seed)
    bpm = float(rng.choice([96, 104, 112, 120]))
    beat = 60 / bpm
    root = float(rng.choice([196.0, 220.0, 246.94, 261.63]))  # G3 A3 B3 C4
    major = [0, 2, 4, 5, 7, 9, 11]
    progs = [[0, 5, 3, 4], [0, 3, 4, 3], [0, 4, 5, 3], [5, 3, 0, 4]]
    prog = progs[int(rng.integers(len(progs)))]
    n = int(seconds * SR) + SR
    out = np.zeros(n, np.float32)

    def note(f, dur, amp):
        # Karplus-Strong pluck
        L = int(SR / f)
        buf = rng.uniform(-1, 1, L).astype(np.float32)
        m = int(dur * SR)
        y = np.zeros(m, np.float32)
        for i in range(m):
            y[i] = buf[i % L]
            buf[i % L] = 0.996 * 0.5 * (buf[i % L] + buf[(i + 1) % L])
        return y * amp

    def sc(deg, octv=0):
        return root * 2 ** ((major[deg % 7] + 12 * (deg // 7) + 12 * octv) / 12)

    cache = {}
    t = 0.0
    bar = 0
    while t < seconds + 0.5:
        chord = prog[bar % len(prog)]
        for b in range(4):
            for half in range(2):
                pos = t + (b + half * 0.5) * beat
                i = int(pos * SR)
                if i >= n:
                    break
                deg = chord + [0, 2, 4, 2][(b * 2 + half) % 4]
                f = sc(deg)
                key = round(f, 1)
                if key not in cache:
                    cache[key] = note(f, beat * 0.9, 0.22)
                s = cache[key][: n - i]
                out[i:i + len(s)] += s
            # bass on beats 1 and 3
            if b in (0, 2):
                i = int((t + b * beat) * SR)
                tt = np.arange(int(beat * 0.9 * SR)) / SR
                fb = sc(chord, -1)
                s = (np.sin(2 * np.pi * fb * tt) * _env(len(tt), .005, .25) * .35).astype(np.float32)
                if i < n:
                    s = s[: n - i]
                    out[i:i + len(s)] += s
            # shaker on off-beats
            i = int((t + (b + .5) * beat) * SR)
            m = int(0.05 * SR)
            if i + m < n:
                s = (rng.standard_normal(m) * _env(m, .001, .015) * .06).astype(np.float32)
                out[i:i + m] += s
        t += 4 * beat
        bar += 1
    return out[: int(seconds * SR)]


# ------------------------------------------------------------------ mixing
def lufs(x_stereo: np.ndarray) -> float:
    import pyloudnorm as pyln
    return float(pyln.Meter(SR).integrated_loudness(x_stereo))


def finalize(voice: np.ndarray, music: np.ndarray, sfx: np.ndarray, speech_mask: np.ndarray,
             silent_mask: np.ndarray) -> np.ndarray:
    """Duck music under speech, cut it in silent beats, normalise to -16 LUFS, peak <= -1.5 dBFS."""
    n = max(len(voice), len(music), len(sfx))
    def pad(a):
        return np.pad(a, (0, n - len(a)))
    voice, music, sfx = pad(voice), pad(music), pad(sfx)
    sm, qm = pad(speech_mask), pad(silent_mask)
    # smooth masks (~80 ms)
    k = int(0.08 * SR)
    ker = np.ones(k, np.float32) / k
    sm = np.convolve(sm, ker, mode="same")
    qm = np.convolve(qm, ker, mode="same")
    music_gain = 0.55 * (1 - 0.7 * sm) * (1 - qm)
    mono = voice * 1.0 + music * music_gain + sfx * 0.8
    mono = _lowpass(mono.astype(np.float64), 15000)
    target = CONFIG["audio"]["target_lufs"]
    ceiling = 10 ** (-3.0 / 20)  # leaves headroom for AAC overshoot (gate: <= -1 dBTP after encoding)
    for _ in range(4):
        stereo = np.stack([mono, mono], axis=1)
        mono = mono * 10 ** ((target - lufs(stereo)) / 20)
        mono = _limit(mono, ceiling)
    stereo = np.stack([mono, mono], axis=1)
    log(f"audio: {lufs(stereo):.1f} LUFS, peak {20 * np.log10(_true_peak(mono) + 1e-9):.1f} dBFS")
    return stereo.astype(np.float32)


def _lowpass(x: np.ndarray, fc: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    taper = np.clip((fc + 1500 - f) / 1500, 0, 1)
    return np.fft.irfft(X * taper, n=len(x))


def _limit(x: np.ndarray, ceiling: float, block: int = 64, release_s: float = 0.08) -> np.ndarray:
    """Look-ahead gain limiter (no waveshaping, so no new harmonics)."""
    n = len(x)
    nb = int(np.ceil(n / block))
    pad = np.pad(np.abs(x), (0, nb * block - n))
    peaks = pad.reshape(nb, block).max(axis=1) * 1.02
    # look ahead/behind one block
    peaks = np.maximum.reduce([peaks, np.roll(peaks, 1), np.roll(peaks, -1)])
    g = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9))
    rel = np.exp(-block / (release_s * SR))
    out = np.empty_like(g)
    cur = 1.0
    for i, v in enumerate(g):
        cur = v if v < cur else v + (cur - v) * rel
        out[i] = cur
    gs = np.interp(np.arange(n), np.arange(nb) * block + block / 2, out)
    y = x * np.minimum(gs, np.repeat(out, block)[:n])
    return np.clip(y, -ceiling, ceiling)


def _true_peak(x: np.ndarray) -> float:
    n = len(x)
    if n < 4:
        return float(np.max(np.abs(x)))
    t = np.arange(n)
    t4 = np.arange(0, n - 1, 0.25)
    return float(max(np.max(np.abs(x)), np.max(np.abs(np.interp(t4, t, x)))))


def write_wav(path: Path, stereo: np.ndarray):
    import soundfile as sf
    sf.write(str(path), stereo, SR, subtype="PCM_16")
