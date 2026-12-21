"""Pure-Python Standard MIDI File (.mid) generator for L.U.N.A. and Ableton Live.

Generates Format 0 MIDI files (480 PPQ) with zero external dependencies, saving
them to %USERPROFILE%\\Desktop\\LUNA Beats\\ and mirroring a copy into Ableton's
User Library (Documents\\Ableton\\User Library\\Clips\\LUNA Beats\\) when present.
"""

from __future__ import annotations

import os
import random
import re
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PPQ = 480

NOTE_OFFSETS: dict[str, int] = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
}

# Standard GM / Ableton Drum Rack pitches
KICK = 36
RIM = 37
SNARE = 38
CLAP = 39
HAT_C = 42
HAT_O = 46
CRASH = 49

# Drum patterns per 1-bar (16 sixteenth-note steps)
DRUM_PATTERNS: dict[str, dict[int, list[int]]] = {
    "trap": {
        KICK: [0, 7, 10],
        SNARE: [4, 12],
        CLAP: [12],
        HAT_C: [0, 2, 4, 5, 6, 8, 10, 11, 12, 13, 14, 15],
        HAT_O: [14],
    },
    "drill": {
        KICK: [0, 3, 10, 14],
        SNARE: [6, 12],
        CLAP: [12],
        HAT_C: [0, 3, 6, 8, 11, 14],
        HAT_O: [15],
    },
    "house": {
        KICK: [0, 4, 8, 12],
        CLAP: [4, 12],
        HAT_C: [0, 4, 8, 12],
        HAT_O: [2, 6, 10, 14],
    },
    "techno": {
        KICK: [0, 4, 8, 12],
        RIM: [3, 11, 14],
        CLAP: [4, 12],
        HAT_C: [1, 3, 5, 7, 9, 11, 13, 15],
        HAT_O: [2, 6, 10, 14],
    },
    "boom_bap": {
        KICK: [0, 7, 10],
        SNARE: [4, 12],
        HAT_C: [0, 2, 4, 6, 8, 10, 12, 14],
        HAT_O: [14],
    },
    "lofi": {
        KICK: [0, 6, 10],
        SNARE: [4, 12],
        RIM: [15],
        HAT_C: [0, 2, 4, 6, 8, 10, 12, 14],
    },
    "dnb": {
        KICK: [0, 10],
        SNARE: [4, 12],
        HAT_C: [0, 2, 4, 6, 8, 10, 12, 14, 15],
        HAT_O: [6],
    },
    "afrobeats": {
        KICK: [0, 3, 6, 10, 12],
        RIM: [3, 6, 10, 14],
        CLAP: [12],
        HAT_C: [0, 2, 4, 6, 8, 10, 12, 14],
    },
}

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]

# Chord degree progressions (0-based scale degrees)
PROGRESSIONS: dict[str, list[int]] = {
    "dark": [0, 5, 3, 4],
    "trap": [0, 5, 0, 6],
    "lofi": [0, 3, 5, 4],
    "house": [0, 5, 2, 6],
    "jazz": [1, 4, 0, 5],
    "uplifting": [0, 4, 5, 3],
}


def note_to_midi(value: int | str) -> int:
    """Convert MIDI integer (0..127) or note name ('C3', 'F#4', 'Bb2') to MIDI number."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(127, int(value)))
    s = str(value).strip().upper()
    m = re.fullmatch(r"([A-G][#B]?)(-?\d)", s)
    if not m:
        raise ValueError(f"invalid note name: {value!r}")
    name, oct_s = m.group(1), m.group(2)
    # Ableton/Yamaha convention: C3 = 60
    midi = (int(oct_s) + 2) * 12 + NOTE_OFFSETS[name]
    return max(0, min(127, midi))


def _parse_key(key: str) -> tuple[int, list[int]]:
    raw = (key or "Am").strip()
    m = re.fullmatch(r"([A-Ga-g][#bB]?)\s*(m|min|minor|maj|major)?", raw)
    if not m:
        return 57, MINOR_SCALE  # default A minor (A2=57)
    root_name = m.group(1).upper()
    mode = (m.group(2) or "m").lower()
    root_pc = NOTE_OFFSETS.get(root_name, 9)
    # Root in octave ~2-3 for chords/bass (MIDI 48..59)
    root_midi = 48 + root_pc
    scale = MAJOR_SCALE if mode in ("maj", "major") else MINOR_SCALE
    return root_midi, scale


def _scale_pitch(root: int, scale: list[int], degree: int) -> int:
    octave, idx = divmod(degree, len(scale))
    return root + octave * 12 + scale[idx]


def _vlq(value: int) -> bytes:
    """Encode a non-negative integer as a MIDI variable-length quantity."""
    n = max(0, int(value))
    out = [n & 0x7F]
    n >>= 7
    while n > 0:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.reverse()
    return bytes(out)


def encode_midi(notes: list[tuple[int, float, float, int]], bpm: float = 120.0) -> bytes:
    """Encode (pitch, start_beat, duration_beats, velocity) tuples into a Format 0 SMF."""
    bpm = max(40.0, min(240.0, float(bpm)))
    mpqn = int(round(60_000_000 / bpm))
    events: list[tuple[int, int, bytes]] = []
    # Tempo meta event at tick 0
    events.append((0, 0, b"\xff\x51\x03" + mpqn.to_bytes(3, "big")))
    # 4/4 time signature meta event
    events.append((0, 0, b"\xff\x58\x04\x04\x02\x18\x08"))

    for pitch, start_beat, dur_beats, vel in notes:
        p = max(0, min(127, int(pitch)))
        v = max(1, min(127, int(vel)))
        t_on = max(0, int(round(float(start_beat) * PPQ)))
        t_off = max(t_on + 1, int(round((float(start_beat) + max(0.05, float(dur_beats))) * PPQ)))
        events.append((t_on, 2, bytes([0x90, p, v])))
        events.append((t_off, 1, bytes([0x80, p, 0])))

    events.sort(key=lambda e: (e[0], e[1]))
    track = bytearray()
    last_tick = 0
    for tick, _order, payload in events:
        track.extend(_vlq(tick - last_tick))
        track.extend(payload)
        last_tick = tick
    track.extend(b"\x00\xff\x2f\x00")  # End of track

    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ)
    body = b"MTrk" + struct.pack(">I", len(track)) + bytes(track)
    return header + body


def generate_drum_notes(style: str, bars: int, seed: int | None = None) -> list[tuple[int, float, float, int]]:
    rng = random.Random(seed if seed is not None else 42)
    key = style.strip().lower().replace("-", "_").replace(" ", "_")
    pat = DRUM_PATTERNS.get(key, DRUM_PATTERNS["trap"])
    notes: list[tuple[int, float, float, int]] = []
    for bar in range(max(1, min(16, int(bars)))):
        base = bar * 4.0
        if bar == 0:
            notes.append((CRASH, 0.0, 2.0, 92))
        for pitch, steps in pat.items():
            for st in steps:
                beat = base + st * 0.25
                base_vel = 112 if pitch == KICK else 104 if pitch in (SNARE, CLAP) else 76
                vel = max(40, min(127, base_vel + rng.randint(-12, 10)))
                dur = 0.20 if pitch in (HAT_C, RIM) else 0.35
                notes.append((pitch, beat, dur, vel))
        # Subtle fill on last bar
        if bar == bars - 1 and key in ("trap", "boom_bap", "lofi", "drill"):
            notes.append((SNARE, base + 3.5, 0.2, 86))
            notes.append((SNARE, base + 3.75, 0.2, 102))
    return notes


def generate_chord_notes(style: str, key: str, bars: int) -> list[tuple[int, float, float, int]]:
    root, scale = _parse_key(key)
    prog = PROGRESSIONS.get(style.strip().lower(), PROGRESSIONS["dark"])
    notes: list[tuple[int, float, float, int]] = []
    for bar in range(max(1, min(16, int(bars)))):
        deg = prog[bar % len(prog)]
        # Build 7th chord (1, 3, 5, 7)
        chord = [_scale_pitch(root, scale, deg + off) for off in (0, 2, 4, 6)]
        start = bar * 4.0
        for idx, p in enumerate(chord):
            vel = 88 - idx * 4
            if style.strip().lower() == "house":
                # Syncopated house stabs
                for sub in (0.0, 0.75, 1.5, 2.5, 3.25):
                    notes.append((p, start + sub, 0.45, vel))
            else:
                notes.append((p, start, 3.85, vel))
    return notes


def generate_bass_notes(style: str, key: str, bars: int) -> list[tuple[int, float, float, int]]:
    root, scale = _parse_key(key)
    bass_root = root - 12  # deep bass / 808 octave
    prog = PROGRESSIONS.get(style.strip().lower(), PROGRESSIONS["dark"])
    notes: list[tuple[int, float, float, int]] = []
    for bar in range(max(1, min(16, int(bars)))):
        deg = prog[bar % len(prog)]
        p = _scale_pitch(bass_root, scale, deg)
        start = bar * 4.0
        if style.strip().lower() in ("house", "techno"):
            for sub in (0.5, 1.5, 2.5, 3.5):
                notes.append((p, start + sub, 0.4, 108))
        else:
            notes.append((p, start, 1.6, 114))
            notes.append((p, start + 1.75, 0.7, 98))
            notes.append((p, start + 2.5, 1.2, 106))
    return notes


def generate_melody_notes(style: str, key: str, bars: int, seed: int | None = None) -> list[tuple[int, float, float, int]]:
    rng = random.Random(seed if seed is not None else 7)
    root, scale = _parse_key(key)
    mel_root = root + 12  # upper melodic octave
    prog = PROGRESSIONS.get(style.strip().lower(), PROGRESSIONS["dark"])
    notes: list[tuple[int, float, float, int]] = []
    for bar in range(max(1, min(16, int(bars)))):
        deg = prog[bar % len(prog)]
        start = bar * 4.0
        rhythm = [0.0, 0.5, 1.0, 2.0, 2.75, 3.5] if bar % 2 == 0 else [0.0, 1.0, 1.5, 2.5, 3.0]
        for sub in rhythm:
            offset = rng.choice([0, 2, 4, 5, 7])
            p = _scale_pitch(mel_root, scale, deg + offset)
            dur = rng.choice([0.4, 0.65, 0.9])
            vel = rng.randint(76, 104)
            notes.append((p, start + sub, dur, vel))
    return notes


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return (cleaned[:48] or "luna_beat")


def create_midi(
    *,
    kind: str = "drums",
    style: str = "trap",
    bpm: float = 120.0,
    key: str = "Am",
    bars: int = 4,
    name: str | None = None,
    notes: list[dict[str, Any]] | None = None,
    out_dir: Path | None = None,
    reveal: bool = False,
) -> dict[str, Any]:
    """Generate a Standard MIDI File (.mid) and save it for easy DAW drag-and-drop."""
    k = kind.strip().lower()
    if k == "drums":
        raw_notes = generate_drum_notes(style, bars)
    elif k == "chords":
        raw_notes = generate_chord_notes(style, key, bars)
    elif k == "bass":
        raw_notes = generate_bass_notes(style, key, bars)
    elif k == "melody":
        raw_notes = generate_melody_notes(style, key, bars)
    elif k == "custom":
        raw_notes = []
        for item in notes or []:
            if not isinstance(item, dict):
                continue
            raw_notes.append(
                (
                    note_to_midi(item.get("pitch", 60)),
                    float(item.get("start_beat", 0.0)),
                    float(item.get("duration_beats", 0.5)),
                    int(item.get("velocity", 100)),
                )
            )
        if not raw_notes:
            raise ValueError("custom MIDI requires at least one note")
    else:
        raise ValueError(f"unknown MIDI kind {kind!r}; expected drums, chords, bass, melody, or custom")

    data = encode_midi(raw_notes, bpm=bpm)
    stamp = int(time.time()) % 100_000
    filename = f"{_slug(name or f'{style}_{k}_{int(bpm)}bpm')}_{stamp}.mid"

    target_dir = out_dir or (Path.home() / "Desktop" / "LUNA Beats")
    target_dir.mkdir(parents=True, exist_ok=True)
    primary_path = target_dir / filename
    primary_path.write_bytes(data)

    ableton_copy: str | None = None
    if out_dir is None:
        ableton_lib = Path.home() / "Documents" / "Ableton" / "User Library"
        if ableton_lib.is_dir():
            clips_dir = ableton_lib / "Clips" / "LUNA Beats"
            clips_dir.mkdir(parents=True, exist_ok=True)
            mirror = clips_dir / filename
            mirror.write_bytes(data)
            ableton_copy = str(mirror)

    if reveal and sys.platform == "win32":
        try:
            subprocess.Popen(["explorer", f"/select,{primary_path}"])
        except Exception:
            pass

    result: dict[str, Any] = {
        "ok": True,
        "path": str(primary_path),
        "filename": filename,
        "kind": k,
        "style": style,
        "bpm": bpm,
        "key": key,
        "bars": bars,
        "note_count": len(raw_notes),
    }
    if ableton_copy:
        result["ableton_library_path"] = ableton_copy
    return result
