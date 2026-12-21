"""Unit tests for L.U.N.A. MIDI beat generator and Live tool reliability fixes."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from freefall.act.events import HeldState, plan_events
from freefall.act.mapping import Mapping
from freefall.capture.ring import FrameRing
from freefall.commands import parse_line
from freefall.live.agent import LiveAgent
from freefall.midi_gen import create_midi, note_to_midi
from freefall.types import DisplayGeometry, Frame


def _frame(w: int = 1280, h: int = 720) -> Frame:
    buf = BytesIO()
    Image.new("RGB", (w, h), "black").save(buf, "JPEG")
    return Frame(buf.getvalue(), w, h, 0.1, changed=True, display=DisplayGeometry(1, 0, 0, w, h, 1.0, True))


def test_note_to_midi_ableton_convention():
    assert note_to_midi(36) == 36
    assert note_to_midi("C3") == 60
    assert note_to_midi("F#4") == 78
    assert note_to_midi("Bb2") == 58


def test_create_midi_generates_valid_smf_files(tmp_path: Path):
    for style in ("trap", "house", "lofi"):
        res = create_midi(kind="drums", style=style, bpm=132, bars=4, out_dir=tmp_path, reveal=False)
        assert res["ok"] is True
        assert res["note_count"] > 10
        data = Path(res["path"]).read_bytes()
        assert data[:4] == b"MThd"
        assert b"MTrk" in data
        assert data.endswith(b"\x00\xff\x2f\x00")

    for kind in ("chords", "bass", "melody"):
        res = create_midi(kind=kind, style="dark", key="Am", bpm=128, bars=4, out_dir=tmp_path, reveal=False)
        assert res["ok"] is True and res["note_count"] >= 4
        assert Path(res["path"]).read_bytes()[:4] == b"MThd"

    custom = create_midi(
        kind="custom",
        bpm=140,
        bars=1,
        out_dir=tmp_path,
        reveal=False,
        notes=[
            {"pitch": "C3", "start_beat": 0.0, "duration_beats": 1.0, "velocity": 110},
            {"pitch": "G3", "start_beat": 1.0, "duration_beats": 1.0, "velocity": 95},
        ],
    )
    assert custom["ok"] is True and custom["note_count"] == 2
    assert Path(custom["path"]).read_bytes()[:4] == b"MThd"


def test_create_midi_defaults_to_reveal_true():
    import inspect

    sig = inspect.signature(create_midi)
    assert sig.parameters["reveal"].default is True


def test_live_agent_auto_normalizes_bare_shortcuts_and_open():
    ring = FrameRing(2)
    ring.push(_frame(), seq=1)
    session = SimpleNamespace(ring=ring)
    agent = LiveAgent(session, SimpleNamespace(full_duplex=False), None, None)

    resolved, err = asyncio.run(agent._resolve_line("ctrl+enter"))
    assert err is None
    assert resolved == "press ctrl+enter"

    resolved_space, err_space = asyncio.run(agent._resolve_line("space"))
    assert err_space is None
    assert resolved_space == "press space"

    resolved_open, err_open = asyncio.run(agent._resolve_line('open "gmail"'))
    assert err_open is None
    assert resolved_open == 'open "gmail"'


def test_ableton_drag_holds_start_and_end():
    cmd = parse_line("drag 100 200 500 200", width=1280, height=720)
    mapping = Mapping(shot_w=1280, shot_h=720, origin_x=0, origin_y=0, width_pt=1280, height_pt=720)
    evs = plan_events(cmd, mapping, HeldState())
    down_idx = next(i for i, e in enumerate(evs) if e.kind == "mouse_down")
    up_idx = next(i for i, e in enumerate(evs) if e.kind == "mouse_up")
    assert evs[down_idx + 1].kind == "sleep" and evs[down_idx + 1].ms >= 80
    assert evs[up_idx - 1].kind == "sleep" and evs[up_idx - 1].ms >= 60
