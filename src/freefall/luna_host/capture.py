"""DPI-aware Windows screen capture with ChangeGate and post-action burst frames."""

from __future__ import annotations

import asyncio
import ctypes
import sys
import time
from dataclasses import dataclass
from io import BytesIO
from typing import Awaitable, Callable

import mss
from PIL import Image

from ..capture.displays_win import list_displays
from ..capture.gate import ChangeGate, downscale
from ..types import DisplayGeometry

MDT_EFFECTIVE_DPI = 0


def _monitor_scale(display: DisplayGeometry) -> float:
    """Best-effort Windows per-monitor DPI scale (e.g. 1.0, 1.25, 1.5, 2.0)."""
    if sys.platform != "win32":
        return display.scale or 1.0
    try:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        pt = wintypes.POINT(int(display.x + display.width_pt / 2), int(display.y + display.height_pt / 2))
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return 1.0
        dpi_x = wintypes.UINT(96)
        dpi_y = wintypes.UINT(96)
        hr = shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
        if hr == 0 and dpi_x.value > 0:
            return round(dpi_x.value / 96.0, 3)
    except Exception:
        pass
    return display.scale or 1.0


def get_windows_displays() -> list[DisplayGeometry]:
    """Return displays with accurate DPI scale factors."""
    displays = list_displays()
    out: list[DisplayGeometry] = []
    for d in displays:
        scale = _monitor_scale(d)
        out.append(
            DisplayGeometry(
                display_id=d.display_id,
                x=d.x,
                y=d.y,
                width_pt=d.width_pt,
                height_pt=d.height_pt,
                scale=scale,
                is_main=d.is_main,
            )
        )
    return out


@dataclass
class FrameSnapshot:
    seq: int
    jpeg: bytes
    width: int
    height: int
    display: DisplayGeometry
    captured_ts: float
    sent_ts: float


SPEED_FPS = {
    "deliberate": 2.0,
    "balanced": 2.5,
    "fast": 4.0,
}


class ScreenCapturer:
    """Async screen capturer pushing JPEG frames with change gating and bursts."""

    def __init__(
        self,
        display: DisplayGeometry,
        on_frame: Callable[[FrameSnapshot], Awaitable[None]],
        *,
        max_edge: int = 1600,
        jpeg_quality: int = 82,
        speed: str = "balanced",
    ) -> None:
        self.display = display
        self.on_frame = on_frame
        self.max_edge = max_edge
        self.jpeg_quality = jpeg_quality
        self.fps = SPEED_FPS.get(speed, 2.5)
        self.gate = ChangeGate(threshold=1.5, heartbeat_s=2.0)
        self.seq = 0
        self.latest: FrameSnapshot | None = None
        self._burst = asyncio.Event()
        self._running = False
        self._task: asyncio.Task | None = None
        self._t0 = time.monotonic()

    def set_speed(self, speed: str) -> None:
        self.fps = SPEED_FPS.get(speed, 2.5)

    def trigger_burst(self) -> None:
        """Request an immediate fresh frame bypassing the change gate cooldown."""
        self._burst.set()

    def _grab_once(self) -> tuple[bytes, int, int, Image.Image, float]:
        captured = time.monotonic() - self._t0
        region = {
            "left": int(self.display.x),
            "top": int(self.display.y),
            "width": int(self.display.width_pt),
            "height": int(self.display.height_pt),
        }
        with mss.MSS() as sct:
            shot = sct.grab(region)
        pixels = getattr(shot, "raw", None) or shot.bgra
        img = Image.frombytes("RGB", shot.size, pixels, "raw", "BGRX")
        img = downscale(img, self.max_edge)
        buf = BytesIO()
        img.save(buf, "JPEG", quality=self.jpeg_quality, optimize=False)
        return buf.getvalue(), img.width, img.height, img, captured

    async def capture_now(self, *, force: bool = False) -> FrameSnapshot | None:
        jpeg, w, h, img, captured = await asyncio.to_thread(self._grab_once)
        now = time.monotonic() - self._t0
        keep, _changed, _score = self.gate.check(img, now)
        if not force and not keep:
            return None
        self.seq += 1
        snap = FrameSnapshot(
            seq=self.seq,
            jpeg=jpeg,
            width=w,
            height=h,
            display=self.display,
            captured_ts=captured,
            sent_ts=now,
        )
        self.latest = snap
        await self.on_frame(snap)
        return snap

    async def _loop(self) -> None:
        # Send first frame immediately so Brain has context right away
        try:
            await self.capture_now(force=True)
        except Exception:
            pass
        while self._running:
            interval = 1.0 / max(0.5, self.fps)
            try:
                await asyncio.wait_for(self._burst.wait(), timeout=interval)
                self._burst.clear()
                await asyncio.sleep(0.12)
                await self.capture_now(force=True)
            except TimeoutError:
                try:
                    await self.capture_now(force=False)
                except Exception:
                    await asyncio.sleep(0.25)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(0.25)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
