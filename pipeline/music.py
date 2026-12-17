"""Original comedy background music, composed per clip and played with real-instrument samples.

The notes are generated here (original melodies built from hand-written motifs, so no copyrighted music)
and rendered with FluidSynth + the FluidR3 General MIDI soundfont (MIT licence, Ubuntu package
`fluid-soundfont-gm`). Royalty-free and identical on every run for the same seed.
"""
from __future__ import annotations

import random
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

SF2_CANDIDATES = ["/usr/share/sounds/sf2/FluidR3_GM.sf2", "/usr/share/sounds/sf2/default-GM.sf2"]
TPB = 480  # ticks per beat

MAJOR = [0, 2, 4, 5, 7, 9, 11]
# chord roots as scale degrees (0 = I)
PROGS = {
    "pop": [[0, 5, 3, 4], [0, 3, 4, 4], [0, 4, 5, 3], [3, 4, 0, 0]],
    "jazz": [[1, 4, 0, 5], [0, 5, 1, 4], [2, 5, 1, 4]],
}
# hand-written motifs: (scale degree offset from chord root or None for rest, length in eighths)
MOTIFS = {
    "sneak": [[(0, 1), (None, 1), (2, 1), (None, 1), (4, 1), (3, 1), (2, 1), (None, 1)],
              [(4, 1), (None, 1), (4, 1), (5, 1), (4, 1), (None, 1), (2, 2)],
              [(0, 1), (1, 1), (2, 1), (None, 1), (0, 1), (None, 1), (-1, 2)],
              [(2, 1), (None, 1), (1, 1), (None, 1), (0, 2), (None, 2)]],
    "bounce": [[(0, 1), (2, 1), (4, 2), (2, 1), (4, 1), (7, 2)],
               [(5, 2), (4, 1), (2, 1), (4, 2), (None, 2)],
               [(4, 1), (5, 1), (4, 1), (2, 1), (0, 2), (2, 2)],
               [(0, 3), (None, 1), (4, 2), (2, 2)]],
    "swing": [[(4, 2), (2, 1), (4, 1), (None, 2), (6, 2)],
              [(5, 3), (4, 1), (2, 2), (None, 2)],
              [(2, 1), (4, 1), (6, 2), (4, 1), (2, 1), (None, 2)],
              [(0, 4), (None, 4)]],
    "march": [[(0, 1), (None, 1), (2, 1), (None, 1), (4, 1), (None, 1), (2, 1), (None, 1)],
              [(4, 2), (5, 1), (4, 1), (2, 2), (0, 2)],
              [(1, 1), (None, 1), (3, 1), (None, 1), (5, 1), (None, 1), (3, 1), (None, 1)],
              [(4, 2), (2, 2), (0, 2), (None, 2)]],
}

STYLES = {
    # name: (tempo range, prog family, motif set, lead programs, bass program, comp program, groove)
    "pizzicato_sneak": ((100, 114), "pop", "sneak", [45], 70, None, "sneak"),
    "ukulele_bounce": ((112, 126), "pop", "bounce", [9, 13], 32, 24, "bounce"),
    "lounge_swing": ((92, 106), "jazz", "swing", [11], 32, 4, "swing"),
    "marimba_soi": ((104, 118), "pop", "bounce", [12, 73], 32, 24, "latin"),
    "oompah_march": ((108, 120), "pop", "march", [71], 58, None, "march"),
}


def soundfont() -> str | None:
    for p in SF2_CANDIDATES:
        if Path(p).exists():
            return p
    return None


def available() -> bool:
    return bool(soundfont() and shutil.which("fluidsynth"))


def pick_style(seed: int, scene: str, teller: str, slot: int = 1) -> str:
    rng = random.Random(seed)
    if teller == "boss_nui" and rng.random() < 0.7:
        return "lounge_swing"
    pool = {"night_soi": ["pizzicato_sneak", "ukulele_bounce", "marimba_soi"],
            "sunset_street": ["ukulele_bounce", "marimba_soi", "oompah_march"],
            "neon_arcade": ["pizzicato_sneak", "lounge_swing", "oompah_march"],
            "rooftop": ["lounge_swing", "pizzicato_sneak", "ukulele_bounce"]}.get(scene, list(STYLES))
    # different style per clip of the day (slot) while still rotating day to day
    return pool[(rng.randrange(len(pool)) + slot) % len(pool)] if slot else rng.choice(pool)


def compose(seconds: float, seed: int, style: str) -> Path:
    import mido
    rng = random.Random(seed)
    (tlo, thi), fam, motif_set, leads, bass_prog, comp_prog, groove = STYLES[style]
    bpm = rng.randint(tlo, thi)
    key = rng.choice([0, 2, 3, 5, 7, 8, 10]) + 60  # C, D, Eb, F, G, Ab, Bb
    prog = rng.choice(PROGS[fam])
    motifs = MOTIFS[motif_set][:]
    rng.shuffle(motifs)
    order = [0, 1, 0, 2, 0, 1, 3, 3]  # call / response form over 8 bars
    lead = rng.choice(leads)

    def note_of(deg, octave=0):
        o, d = divmod(deg, 7)
        return key + MAJOR[d] + 12 * (o + octave)

    mid = mido.MidiFile(ticks_per_beat=TPB)
    tracks = {}

    def track(ch, program, vol):
        t = mido.MidiTrack()
        mid.tracks.append(t)
        if ch != 9:
            t.append(mido.Message("program_change", channel=ch, program=program, time=0))
        t.append(mido.Message("control_change", channel=ch, control=7, value=vol, time=0))
        t.append(mido.Message("control_change", channel=ch, control=91, value=30, time=0))  # a little reverb
        tracks[ch] = []
        return t

    track(0, lead, 100)
    track(1, bass_prog, 92)
    if comp_prog is not None:
        track(2, comp_prog, 62)
    track(9, 0, 70)
    tempo_track = mido.MidiTrack()
    mid.tracks.insert(0, tempo_track)
    tempo_track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))

    def add(ch, start, dur, pitch, vel):
        start = max(0, start + rng.randint(-6, 6))  # humanise
        vel = max(20, min(127, vel + rng.randint(-8, 8)))
        tracks[ch].append((start, "on", pitch, vel))
        tracks[ch].append((start + max(30, dur), "off", pitch, 0))

    bar_ticks = 4 * TPB
    eighth = TPB // 2
    swing = groove == "swing"
    n_bars = int(np.ceil(seconds * bpm / 60 / 4)) + 1
    for bar in range(n_bars):
        root = prog[bar % len(prog)]
        b0 = bar * bar_ticks
        # ---- lead melody (rests on the first bar so speech starts clean)
        if bar % 8 != 0 or bar > 0:
            mot = motifs[order[bar % 8] % len(motifs)]
            pos = 0
            for deg, ln in mot:
                st = pos * eighth
                if swing and (pos % 2 == 1):
                    st += eighth // 3
                if deg is not None:
                    dur = int(ln * eighth * (0.45 if groove in ("sneak", "march") else 0.9))
                    add(0, b0 + st, dur, note_of(root + deg, 1 if lead in (9, 13, 73) else 0), 88)
                pos += ln
        # ---- bass
        if groove == "swing":  # walking bass
            walk = [0, 2, 4, 5] if rng.random() < .5 else [0, 4, 2, 1]
            for i, dg in enumerate(walk):
                add(1, b0 + i * TPB, int(TPB * .9), note_of(root + dg, -2), 92)
        elif groove == "march":  # oom-pah
            for i in range(4):
                if i % 2 == 0:
                    add(1, b0 + i * TPB, int(TPB * .5), note_of(root + (0 if i == 0 else 4), -2), 100)
        else:
            for i, dg in [(0, 0), (2, 4)] if groove != "latin" else [(0, 0), (1.5, 4), (2, 4), (3, 0)]:
                add(1, b0 + int(i * TPB), int(TPB * (0.4 if groove == "sneak" else 0.8)),
                    note_of(root + dg, -2), 96)
        # ---- comping chords
        if comp_prog is not None:
            chord = [note_of(root + d, -1) for d in ((0, 2, 4, 6) if groove == "swing" else (0, 2, 4))]
            hits = [1, 3] if groove != "bounce" else [0.5, 1.5, 2.5, 3.5]
            if groove == "latin":
                hits = [0, 0.75, 1.5, 2.5, 3]
            for h in hits:
                for p in chord:
                    add(2, b0 + int(h * TPB), int(TPB * .35), p, 70)
        # ---- percussion (GM drum map)
        for i in range(8):
            t = b0 + i * eighth
            if groove == "sneak":
                if i % 2 == 1:
                    add(9, t, 60, 42, 46)      # closed hat on the off-beats
                if i in (2, 6):
                    add(9, t, 60, 37, 60)      # side stick
            elif groove == "bounce":
                if i in (0, 4):
                    add(9, t, 60, 36, 56)
                if i in (2, 6):
                    add(9, t, 60, 38, 50)
                add(9, t, 40, 70, 40)          # maracas
            elif groove == "swing":
                if i % 2 == 0:
                    add(9, t, 60, 51, 50)      # ride
                if i in (2, 6):
                    add(9, t, 60, 44, 45)      # pedal hat
            elif groove == "latin":
                add(9, t, 40, 60 if i % 3 else 61, 55)  # bongos
                if i in (0, 3, 6):
                    add(9, t, 40, 75, 50)      # claves
            elif groove == "march":
                if i in (2, 6):
                    add(9, t, 60, 38, 55)
                if i in (0, 4):
                    add(9, t, 60, 36, 65)
    for ch, evs in tracks.items():
        t = next(tr for tr in mid.tracks[1:] if any(getattr(m, "channel", None) == ch for m in tr))
        evs.sort(key=lambda e: (e[0], e[1] == "on"))
        last = 0
        for tick, kind, pitch, vel in evs:
            typ = "note_on" if kind == "on" else "note_off"
            t.append(mido.Message(typ, channel=ch, note=pitch, velocity=vel, time=tick - last))
            last = tick
    out = Path(tempfile.mkdtemp()) / "bed.mid"
    mid.save(out)
    return out


def render_bed(seconds: float, seed: int, style: str, sr: int) -> np.ndarray:
    import soundfile as sf
    midi = compose(seconds, seed, style)
    wav = midi.with_suffix(".wav")
    subprocess.run(["fluidsynth", "-ni", "-q", "-g", "0.7", "-r", str(sr), "-F", str(wav), soundfont(), str(midi)],
                   check=True, capture_output=True)
    y, fsr = sf.read(str(wav), dtype="float32")
    shutil.rmtree(midi.parent, ignore_errors=True)
    if y.ndim > 1:
        y = y.mean(axis=1)
    n = int(seconds * sr)
    y = np.pad(y, (0, max(0, n - len(y))))[:n]
    fade = int(0.6 * sr)
    y[-fade:] *= np.linspace(1, 0, fade)
    peak = float(np.max(np.abs(y))) or 1.0
    return (y / peak * 0.8).astype(np.float32)
