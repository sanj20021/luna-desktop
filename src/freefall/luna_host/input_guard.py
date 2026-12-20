"""Self-driving takeover guard & double-Esc killswitch for Windows.

Wraps Freefall's listen-only WH_KEYBOARD_LL / WH_MOUSE_LL hooks (ignoring
OUR_TAG events posted by SendInput):
- Single Esc: clears overlay annotations.
- Double Esc within 1.0 s: emergency hard stop (releases held keys/buttons).
- Physical mouse move (> 14 px during active Drive execution) or keypress:
  yields & pauses control back to the user like a self-driving car.
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import time
from ctypes import wintypes
from typing import Callable

from .._win32 import OUR_TAG

VK_ESCAPE = 0x1B
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_SPACE = 0x20
MODIFIER_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}


class InputGuard:
    """Listens for real user input and dispatches Esc / yield callbacks."""

    DOUBLE_ESC_WINDOW_S = 1.0
    MOVE_THRESHOLD_PX = 14.0

    def __init__(
        self,
        *,
        on_single_esc: Callable[[], None],
        on_double_esc: Callable[[], None],
        on_user_yield: Callable[[str], None],
        is_driving: Callable[[], bool],
    ) -> None:
        self.on_single_esc = on_single_esc
        self.on_double_esc = on_double_esc
        self.on_user_yield = on_user_yield
        self.is_driving = is_driving
        self.error: str | None = None
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._hook_thread_id: int | None = None
        self._last_esc_t = 0.0
        self._anchor_pos: tuple[int, int] | None = None
        self._last_yield_t = 0.0

    def reset_mouse_anchor(self) -> None:
        self._anchor_pos = None

    def handle(self, kind: str, keycode: int | None, tagged: bool) -> None:
        if tagged:
            return
        now = time.monotonic()

        if kind == "key_down" and keycode == VK_ESCAPE:
            if now - self._last_esc_t <= self.DOUBLE_ESC_WINDOW_S:
                self._last_esc_t = 0.0
                self.on_double_esc()
            else:
                self._last_esc_t = now
                self.on_single_esc()
            return

        if not self.is_driving():
            self._anchor_pos = None
            return

        if now - self._last_yield_t < 0.6:
            return

        if kind == "key_down":
            # Ignore lone modifiers and Ctrl+Space (used to summon L.U.N.A.)
            if keycode in MODIFIER_VKS or keycode == VK_SPACE:
                return
            self._last_yield_t = now
            self.on_user_yield("keyboard")
            return

        if kind == "mouse_down" or kind == "scroll":
            self._last_yield_t = now
            self.on_user_yield("mouse")
            return

        if kind == "mouse_move":
            pt = self._cursor_pos()
            if pt is None:
                return
            if self._anchor_pos is None:
                self._anchor_pos = pt
                return
            dist = math.hypot(pt[0] - self._anchor_pos[0], pt[1] - self._anchor_pos[1])
            if dist >= self.MOVE_THRESHOLD_PX:
                self._anchor_pos = pt
                self._last_yield_t = now
                self.on_user_yield("mouse")

    def _cursor_pos(self) -> tuple[int, int] | None:
        if sys.platform != "win32":
            return None
        try:
            pt = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
        return None

    def start(self) -> None:
        if sys.platform != "win32" or self._thread is not None:
            return
        from ..act.interrupt_win import run_hook

        self._ready.clear()
        self._thread = threading.Thread(target=run_hook, args=(self,), name="luna-input-guard", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def stop(self) -> None:
        if sys.platform != "win32" or self._thread is None:
            return
        from ..act.interrupt_win import stop_hook

        stop_hook(self)
        self._thread = None
