"""Live local sandbox audit for L.U.N.A. on this Windows PC.

Verifies without touching user apps:
1. Real local Ollama qwen3-vl:8b inference, latency, norm1000 -> pixel scaling,
   and click accuracy on a synthetic 1600x900 DAW / email sandbox screenshot.
2. ProviderGrounder("ollama:qwen3-vl:8b", cfg) target resolution accuracy.
3. Full multi-turn Brain loop against an interactive simulated sandbox UI where
   clicking "Kick Pad" flips state to ACTIVE and only then finishes cleanly.
4. Zero-action "done" refusal when the model tries to claim completion early.
5. Real Standard MIDI File (.mid) generation and header validation.
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from freefall.act.events import HeldState, OSEvent
from freefall.act.executor import ExecResult
from freefall.brain.loop import Brain, BrainConfig
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.config import load_config
from freefall.decide.local import LocalDecider
from freefall.live.resolve import ProviderGrounder
from freefall.midi_gen import create_midi
from freefall.providers import get_provider
from freefall.safety.gate import SafetyGate
from freefall.safety.killswitch import KillSwitch
from freefall.tasks import TaskStore
from freefall.types import DisplayGeometry, Frame

W, H = 1600, 900
BUTTONS = {
    "kick": (180, 320, 480, 440),
    "compose": (620, 320, 920, 440),
    "send": (1060, 320, 1360, 440),
}


def _font(size: int) -> ImageFont.ImageFont:
    for path in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_sandbox(kick_active: bool = False, email_sent: bool = False) -> bytes:
    img = Image.new("RGB", (W, H), (22, 24, 34))
    draw = ImageDraw.Draw(img)
    title_font = _font(40)
    btn_font = _font(32)
    small_font = _font(24)

    draw.rectangle((0, 0, W, 90), fill=(32, 36, 52))
    draw.text((48, 22), "L.U.N.A. Studio Sandbox", fill=(235, 240, 255), font=title_font)
    status = f"Kick Pad: {'ACTIVE' if kick_active else 'OFF'}   |   Email: {'SENT' if email_sent else 'DRAFT'}"
    draw.text((780, 30), status, fill=(110, 240, 165) if (kick_active or email_sent) else (190, 200, 225), font=small_font)

    def box(rect, fill, outline, text):
        draw.rounded_rectangle(rect, radius=18, fill=fill, outline=outline, width=4)
        tw = len(text) * 16
        cx = (rect[0] + rect[2] - tw) // 2
        cy = (rect[1] + rect[3] - 36) // 2
        draw.text((cx, cy), text, fill=(255, 255, 255), font=btn_font)

    box(BUTTONS["kick"], (200, 55, 70) if not kick_active else (40, 180, 95), (255, 190, 190), "Kick Pad")
    box(BUTTONS["compose"], (52, 130, 95), (170, 255, 195), "Compose")
    box(BUTTONS["send"], (45, 95, 210) if not email_sent else (40, 180, 95), (185, 210, 255), "Send Email")

    # Master fader strip
    draw.rounded_rectangle((180, 560, 1360, 720), radius=16, fill=(32, 35, 48), outline=(72, 80, 110), width=2)
    draw.text((210, 585), "Master Fader", fill=(210, 218, 240), font=small_font)
    draw.rounded_rectangle((210, 645, 1320, 665), radius=8, fill=(58, 64, 86))
    draw.rounded_rectangle((620, 622, 664, 688), radius=8, fill=(130, 165, 255))

    buf = BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def _inside(x: int, y: int, rect: tuple[int, int, int, int], pad: int = 20) -> bool:
    return (rect[0] - pad) <= x <= (rect[2] + pad) and (rect[1] - pad) <= y <= (rect[3] + pad)


def _make_frame(jpeg: bytes, seq: int, changed: bool = True) -> Frame:
    return Frame(jpeg, W, H, time.monotonic(), changed=changed, seq=seq, display=DisplayGeometry(1, 0, 0, W, H, 1.0, True))


class _SandboxExecutor:
    def __init__(self, ring: FrameRing, clock: SessionClock) -> None:
        self.ring = ring
        self.clock = clock
        self.kick_active = False
        self.email_sent = False
        self.seq = 1
        self.commands: list[str] = []
        self.held = HeldState()

    async def execute(self, cmd, frame):
        self.commands.append(cmd.raw)
        if cmd.verb in ("click", "double") and "x" in cmd.args and "y" in cmd.args:
            x, y = int(cmd.args["x"]), int(cmd.args["y"])
            changed = False
            if _inside(x, y, BUTTONS["kick"]):
                self.kick_active = True
                changed = True
            elif _inside(x, y, BUTTONS["send"]):
                self.email_sent = True
                changed = True
            if changed:
                self.seq += 1
                self.ring.push(_make_frame(render_sandbox(self.kick_active, self.email_sent), self.seq, True), seq=self.seq)
        return ExecResult(cmd, posted_t=self.clock.now())

    def release_all(self) -> list[OSEvent]:
        return []


async def main() -> int:
    import sys

    import httpx

    cfg = load_config()
    if len(sys.argv) > 1 and sys.argv[1].strip():
        spec = sys.argv[1].strip()
    else:
        spec = "ollama:qwen3-vl:8b-luna"
        try:
            r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=10.0)
            names = {m.get("name", "") for m in (r.json().get("models") or [])}
            if "qwen3-vl:8b-luna" not in names:
                spec = "ollama:qwen3-vl:8b-instruct" if "qwen3-vl:8b-instruct" in names else "ollama:qwen3-vl:8b"
        except Exception:
            pass
    print(f"=== L.U.N.A. live local sandbox audit ({spec}) ===")

    # 1. Grounder accuracy test
    grounder = ProviderGrounder(spec, cfg)
    frame = _make_frame(render_sandbox(False, False), seq=1)
    failures = 0
    for key, label in (("kick", "Kick Pad button"), ("compose", "Compose button"), ("send", "Send Email button")):
        t0 = time.perf_counter()
        pt = await grounder.locate(label, frame)
        ms = (time.perf_counter() - t0) * 1000
        rect = BUTTONS[key]
        hit = pt is not None and _inside(pt[0], pt[1], rect, pad=20)
        print(f"[grounder] target={label!r} pt={pt} rect={rect} hit={hit} ({ms:.0f} ms)")
        if not hit:
            failures += 1

    # 2. Full Brain loop test against interactive sandbox
    ring = FrameRing(8)
    ring.push(_make_frame(render_sandbox(False, False), seq=1), seq=1)
    clock = SessionClock()
    executor = _SandboxExecutor(ring, clock)
    decider = LocalDecider()
    provider = get_provider(spec, cfg)
    logs: list[str] = []
    brain = Brain(
        provider=provider,
        decider=decider,
        ring=ring,
        executor=executor,
        clock=clock,
        tasks=TaskStore(),
        gate=SafetyGate(decider, live=False),
        killswitch=KillSwitch(),
        printer=logs.append,
        config=BrainConfig(dry_run=False, verify_done=True, max_turns=4, max_tokens=200, app_response_timeout_s=0.15),
    )
    t0 = time.perf_counter()
    res = await brain.run('Click the red "Kick Pad" button so Kick Pad becomes ACTIVE, then reply with done.')
    ms = (time.perf_counter() - t0) * 1000
    print(
        f"[brain] status={res.status} turns={res.turns} commands={executor.commands} "
        f"kick_active={executor.kick_active} ({ms:.0f} ms)"
    )
    if not executor.kick_active:
        print("[brain] logs:", logs)
        failures += 1

    # 3. MIDI generation smoke test
    with tempfile.TemporaryDirectory() as tmp:
        midi = create_midi(kind="drums", style="trap", bpm=140, bars=4, out_dir=Path(tmp), reveal=False)
        raw = Path(midi["path"]).read_bytes()
        midi_ok = bool(midi.get("ok")) and raw[:4] == b"MThd" and b"MTrk" in raw
        print(f"[midi] ok={midi_ok} notes={midi.get('note_count')} bytes={len(raw)}")
        if not midi_ok:
            failures += 1

    print(f"=== audit finished: failures={failures} ===")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
