"""L.U.N.A. Windows Brain fixes & mid-task steering tests."""

from __future__ import annotations

import asyncio
import sys
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from freefall.act.events import HeldState, plan_events
from freefall.act.executor import ExecResult
from freefall.act.focus import WinFrontApp, make_front_app
from freefall.act.mapping import Mapping
from freefall.brain.loop import Brain, BrainConfig
from freefall.clock import SessionClock
from freefall.commands import parse_line
from freefall.elements import ACTIONABLE
from freefall.live.resolve import match_ax
from freefall.capture.ring import FrameRing
from freefall.safety.gate import SafetyGate
from freefall.types import DisplayGeometry, Frame


def _frame(w: int = 1280, h: int = 720) -> Frame:
    buf = BytesIO()
    Image.new("RGB", (w, h), "black").save(buf, "JPEG")
    return Frame(buf.getvalue(), w, h, 0.1, changed=True, display=DisplayGeometry(1, 0, 0, w, h, 1.0, True))


def test_live_resolve_matches_windows_uia_roles():
    candidates = [
        {"role": "button", "title": "Export Audio", "x": 100, "y": 40, "w": 90, "h": 28},
        {"role": "field", "title": "Search Plugins", "x": 220, "y": 40, "w": 180, "h": 28},
        {"role": "combobox", "title": "Sample Rate", "x": 420, "y": 40, "w": 120, "h": 28},
        {"role": "tab", "title": "Mixer", "x": 100, "y": 90, "w": 80, "h": 26},
        {"role": "slider", "title": "Master Volume", "x": 600, "y": 200, "w": 24, "h": 140},
        {"role": "checkbox", "title": "Loop", "x": 300, "y": 90, "w": 60, "h": 20},
        {"role": "menuitem", "title": "Save As", "x": 10, "y": 60, "w": 100, "h": 24},
    ]
    btn = match_ax("Export Audio button", candidates)
    assert btn is not None and btn[0]["title"] == "Export Audio" and btn[1] >= 0.9

    fld = match_ax("Search Plugins field", candidates)
    assert fld is not None and fld[0]["title"] == "Search Plugins" and fld[1] >= 0.9

    tab = match_ax("Mixer tab", candidates)
    assert tab is not None and tab[0]["title"] == "Mixer" and tab[1] >= 0.9

    slider = match_ax("Master Volume", candidates)
    assert slider is not None and slider[0]["title"] == "Master Volume"

    chk = match_ax("Loop checkbox", candidates)
    assert chk is not None and chk[0]["title"] == "Loop"

    menu = match_ax("Save As menu", candidates)
    assert menu is not None and menu[0]["title"] == "Save As"


def test_elements_actionable_includes_windows_uia_roles():
    for role in ("button", "field", "combobox", "document", "tab", "menuitem", "checkbox", "radio", "slider", "link"):
        assert role in ACTIONABLE


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_win_front_app_instantiates():
    front = make_front_app()
    assert isinstance(front, WinFrontApp)
    # On headless CI desktops GetForegroundWindow can be NULL; just verify no crash and int|None
    pid = front.front_pid()
    assert pid is None or isinstance(pid, int)


def test_daw_drag_interpolates_smoothly():
    cmd = parse_line("drag 100 200 100 400", width=1280, height=720)
    mapping = Mapping(shot_w=1280, shot_h=720, origin_x=0, origin_y=0, width_pt=1280, height_pt=720)
    evs = plan_events(cmd, mapping, HeldState())
    drags = [e for e in evs if e.kind == "mouse_drag"]
    assert len(drags) >= 16
    assert drags[-1].y == pytest.approx(400.5, abs=1.0)


def test_brain_steer_interrupts_without_aborting_and_replans():
    class SteeringProvider:
        name = "fake:steer"
        coordinate_space = "pixels"
        timing = None

        def __init__(self):
            self.calls = 0
            self.contexts: list[str] = []
            self.brain: Brain | None = None

        async def stream(self, messages, *, images=(), tools=(), max_tokens=600):
            self.calls += 1
            self.contexts.append(messages[-1].content)
            if self.calls == 1:
                yield 'say "working"\n'
                assert self.brain is not None
                self.brain.steer("actually circle the reverb knob instead")
                yield 'say "stale"\n'
            else:
                yield 'say "retargeted"\n'
                yield 'done "steered ok"\n'

    class StubExecutor:
        def __init__(self, clock):
            self.clock = clock
            self.held = HeldState()
            self.killswitch = SimpleNamespace(stopped=False, reason="", trigger=lambda r="": None)
            self.commands: list[str] = []

        async def execute(self, cmd, frame):
            self.commands.append(cmd.raw)
            return ExecResult(cmd, posted_t=self.clock.now())

        def release_all(self):
            return []

    async def run():
        clock = SessionClock()
        ring = FrameRing(4)
        ring.push(_frame(), seq=1)
        provider = SteeringProvider()
        executor = StubExecutor(clock)
        brain = Brain(
            provider=provider,
            decider=None,
            ring=ring,
            executor=executor,
            gate=SafetyGate(decider=None, live=False),
            clock=clock,
            config=BrainConfig(max_turns=4, dry_run=True, verify_done=False),
            printer=lambda _s: None,
        )
        provider.brain = brain
        result = await brain.run("explain the mixer")
        return result, provider, executor

    result, provider, executor = asyncio.run(run())
    assert result.status == "done", f"unexpected status={result.status} error={result.error!r}"
    assert provider.calls == 2
    assert "actually circle the reverb knob instead" in provider.contexts[1]
    assert 'say "stale"' not in executor.commands
    assert 'say "retargeted"' in executor.commands


def test_gemini_live_extended_thinking_sets_thinking_level():
    from freefall.live.gemini import GeminiLiveBackend

    thinking = GeminiLiveBackend("gemini-3.8-live-extended-thinking", api_key="test")
    assert thinking.config.thinking_level == "LOW"
    assert thinking.config.media_resolution == "MEDIA_RESOLUTION_MEDIUM"

    plain = GeminiLiveBackend("gemini-3.8-live", api_key="test")
    assert plain.config.thinking_level is None
    assert plain.config.media_resolution == "MEDIA_RESOLUTION_MEDIUM"
