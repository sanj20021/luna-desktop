"""Windows command executor for L.U.N.A. (Drive, Background, Dry-run, Guide).

Maps Brain frame pixels -> physical global coordinates (for SendInput) AND
display-relative logical DIPs (for the Electron overlay cursor & annotations).
Never posts OS input in Guide or Dry-run mode.
"""

from __future__ import annotations

import asyncio
import ctypes
import glob
import os
import shutil
import sys
import time
import webbrowser
from typing import Any, Awaitable, Callable

from .. import draw
from ..act.events import HeldState, plan_events, release_all
from ..act.mapping import Mapping
from ..act.windows import WindowsBackend
from ..commands import Command, GUIDE_VERBS, parse_line
from ..types import DisplayGeometry

SPEED_HOVER_S = {
    "deliberate": 0.35,
    "balanced": 0.10,
    "fast": 0.0,
}

WELL_KNOWN_FOLDERS = {
    "downloads": "Downloads",
    "desktop": "Desktop",
    "documents": "Documents",
    "music": "Music",
    "pictures": "Pictures",
    "videos": "Videos",
}

APP_ALIASES: dict[str, tuple[str, ...]] = {
    "chrome": (
        "chrome.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "google chrome": (
        "chrome.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "edge": (
        "msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    "microsoft edge": (
        "msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    "vscode": ("code.cmd", "code.exe", "code"),
    "vs code": ("code.cmd", "code.exe", "code"),
    "terminal": ("wt.exe", "powershell.exe"),
    "explorer": ("explorer.exe",),
    "files": ("explorer.exe",),
    "notepad": ("notepad.exe",),
    "calc": ("calc.exe",),
    "calculator": ("calc.exe",),
    "paint": ("mspaint.exe",),
}

WELL_KNOWN_WEB_APPS: dict[str, str] = {
    "gmail": "https://mail.google.com",
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "google drive": "https://drive.google.com",
    "google calendar": "https://calendar.google.com",
    "google docs": "https://docs.google.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "twitch": "https://www.twitch.tv",
    "netflix": "https://www.netflix.com",
    "notion": "https://www.notion.so",
    "figma": "https://www.figma.com",
    "soundcloud": "https://soundcloud.com",
    "splice": "https://splice.com",
    "bandcamp": "https://bandcamp.com",
    "plugin boutique": "https://www.pluginboutique.com",
    "wikipedia": "https://www.wikipedia.org",
    "ai studio": "https://aistudio.google.com",
}


def _set_clipboard_paste(backend: WindowsBackend, text: str) -> bool:
    """Fast clipboard-preserved Unicode paste via Ctrl+V for long plain strings."""
    if sys.platform != "win32":
        return False
    try:
        import win32clipboard
        import win32con

        saved = None
        try:
            win32clipboard.OpenClipboard()
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                saved = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()

        # Press Ctrl+V using tagged SendInput
        ctrl_vk = 0xA2
        v_vk = ord("V")
        backend._dispatch(
            backend._vk_inputs(ctrl_vk, up=False)
            + backend._vk_inputs(v_vk, up=False)
            + backend._vk_inputs(v_vk, up=True)
            + backend._vk_inputs(ctrl_vk, up=True)
        )
        time.sleep(0.08)

        if saved is not None:
            try:
                win32clipboard.OpenClipboard()
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(saved, win32con.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


def _find_windows_app(name: str) -> str | None:
    """Resolve an app name to a launchable executable or Start Menu shortcut."""
    target = name.strip()
    if not target:
        return None
    low = target.lower()

    # Well-known user folders
    folder_key = low.removeprefix("the ").removesuffix(" folder").strip()
    if folder_key in WELL_KNOWN_FOLDERS:
        p = os.path.join(os.path.expanduser("~"), WELL_KNOWN_FOLDERS[folder_key])
        if os.path.isdir(p):
            return p

    if os.path.exists(target):
        return target

    # Known Windows app aliases
    for candidate in APP_ALIASES.get(low, ()):
        if os.path.isabs(candidate) and os.path.exists(candidate):
            return candidate
        hit = shutil.which(candidate)
        if hit:
            return hit

    # Executable on PATH
    found = shutil.which(target) or shutil.which(target + ".exe")
    if found:
        return found

    # Windows App Paths registry
    if sys.platform == "win32":
        try:
            import winreg

            for root_hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for suffix in ("", ".exe"):
                    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{target}{suffix}"
                    try:
                        with winreg.OpenKey(root_hive, key_path) as k:
                            val, _ = winreg.QueryValueEx(k, "")
                            if val and os.path.exists(val.strip('"')):
                                return val.strip('"')
                    except OSError:
                        continue
        except Exception:
            pass

    # Start Menu and Desktop shortcuts (.lnk)
    shortcut_dirs = [
        os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.path.expanduser("~"), "Desktop"),
        os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"),
    ]
    for base in shortcut_dirs:
        if not base or not os.path.isdir(base):
            continue
        for lnk in glob.glob(os.path.join(base, "**", "*.lnk"), recursive=True):
            stem = os.path.splitext(os.path.basename(lnk))[0].lower()
            if stem == low or low in stem:
                return lnk
    return None


def _open_target(target: str) -> tuple[bool, str | None, str | None]:
    """Open URL, Windows Settings, folder, local app, or well-known web app."""
    raw = target.strip()
    if raw.startswith(("http://", "https://", "mailto:", "ms-settings:")):
        webbrowser.open(raw)
        return True, raw, None
    low = raw.lower()
    if low in ("settings", "windows settings"):
        try:
            if sys.platform == "win32":
                os.startfile("ms-settings:")  # type: ignore[attr-defined]
            return True, "Windows Settings", None
        except Exception as exc:
            return False, None, f"open_failed: {exc}"
    resolved = _find_windows_app(raw)
    if resolved:
        try:
            if sys.platform == "win32":
                os.startfile(resolved)  # type: ignore[attr-defined]
            return True, os.path.basename(resolved), None
        except Exception as exc:
            return False, None, f"open_failed: {exc}"
    web_url = WELL_KNOWN_WEB_APPS.get(low)
    if web_url:
        try:
            webbrowser.open(web_url)
            return True, web_url, None
        except Exception as exc:
            return False, None, f"open_failed: {exc}"
    return False, None, f"open_not_found: {raw}"


class LunaExecutor:
    """Executes Freefall command lines for L.U.N.A. on Windows."""

    def __init__(
        self,
        display: DisplayGeometry,
        emit_ui: Callable[[dict[str, Any]], Awaitable[None]],
        on_mutated: Callable[[], None],
        *,
        speed: str = "balanced",
    ) -> None:
        self.display = display
        self.emit_ui = emit_ui
        self.on_mutated = on_mutated
        self.speed = speed
        self.held = HeldState()
        self._backend: WindowsBackend | None = WindowsBackend() if sys.platform == "win32" else None
        self._t0 = time.monotonic()

    def set_speed(self, speed: str) -> None:
        if speed in SPEED_HOVER_S:
            self.speed = speed

    def _to_overlay(self, gx: float, gy: float) -> tuple[float, float]:
        scale = self.display.scale if self.display.scale > 0 else 1.0
        return round((gx - self.display.x) / scale, 1), round((gy - self.display.y) / scale, 1)

    def _scale_draw_payload(self, cmd: Command, mapping: Mapping) -> dict[str, Any]:
        verb = draw.base_verb(cmd.verb)
        a = dict(cmd.args)
        payload: dict[str, Any] = {"shape": verb}

        def pt(x: float, y: float) -> dict[str, float]:
            gx, gy = mapping.to_global(x, y)
            ox, oy = self._to_overlay(gx, gy)
            return {"x": ox, "y": oy}

        scale = self.display.scale if self.display.scale > 0 else 1.0
        sx = (mapping.width_pt / max(1, mapping.shot_w)) / scale
        sy = (mapping.height_pt / max(1, mapping.shot_h)) / scale

        if verb in ("box", "highlight", "ellipse"):
            p = pt(a["x"], a["y"])
            payload.update(x=p["x"], y=p["y"], w=round(a["w"] * sx, 1), h=round(a["h"] * sy, 1))
        elif verb == "circle":
            p = pt(a["x"], a["y"])
            payload.update(x=p["x"], y=p["y"], r=round(a["r"] * ((sx + sy) / 2), 1))
        elif verb in ("line", "arrow"):
            p1, p2 = pt(a["x1"], a["y1"]), pt(a["x2"], a["y2"])
            payload.update(x1=p1["x"], y1=p1["y"], x2=p2["x"], y2=p2["y"])
        elif verb == "stroke":
            payload["pts"] = [pt(x, y) for x, y in a.get("pts", [])]
        elif verb in ("pen", "marker"):
            start = pt(a["x"], a["y"])
            moves = [{"dx": round(dx * sx, 1), "dy": round(dy * sy, 1)} for dx, dy in a.get("moves", [])]
            payload.update(x=start["x"], y=start["y"], moves=moves)
        elif verb == "erase":
            if "id" in a:
                payload["eraseId"] = a["id"]
            else:
                p = pt(a["x"], a["y"])
                payload.update(x=p["x"], y=p["y"], w=round(a["w"] * sx, 1), h=round(a["h"] * sy, 1))
        elif verb in ("step", "label", "card", "text"):
            p = pt(a["x"], a["y"])
            payload.update(x=p["x"], y=p["y"])
            if "n" in a:
                payload["n"] = a["n"]
        elif verb == "answer":
            if "x" in a and "y" in a:
                p = pt(a["x"], a["y"])
                payload.update(x=p["x"], y=p["y"])

        for key in ("label", "text", "id", "color", "keep", "width", "speed", "straight", "icon"):
            if key in a:
                payload[key] = a[key]
        return payload

    def release_all_sync(self) -> list[str]:
        evs = release_all(self.held)
        released = [e.key or e.button for e in evs if e.kind in ("key_up", "mouse_up")]
        if self._backend is not None:
            for e in evs:
                try:
                    self._backend.post(e)
                except Exception:
                    pass
        return released

    async def execute_item(
        self,
        item: dict[str, Any],
        frame_w: int,
        frame_h: int,
        session_mode: str,
    ) -> dict[str, Any]:
        cmd_id = item["cmd_id"]
        line = item["line"]
        mode = item.get("mode") or session_mode
        mapping = Mapping(
            shot_w=max(1, frame_w),
            shot_h=max(1, frame_h),
            origin_x=self.display.x,
            origin_y=self.display.y,
            width_pt=self.display.width_pt,
            height_pt=self.display.height_pt,
            display_id=self.display.display_id,
        )

        cmd = parse_line(line, width=frame_w, height=frame_h)
        if not isinstance(cmd, Command):
            return {"cmd_id": cmd_id, "ok": False, "error": f"bad_command: {line}"}

        now = time.monotonic() - self._t0

        # ---- Guide / Draw overlay verbs (never post OS input) ----
        if cmd.verb == "clear":
            await self.emit_ui({"type": "draw.clear"})
            return {"cmd_id": cmd_id, "ok": True, "at": now, "observed": {"via": "overlay"}}

        if cmd.verb in draw.ALL_DRAW_VERBS:
            payload = self._scale_draw_payload(cmd, mapping)
            await self.emit_ui({"type": "draw.command", "data": payload})
            return {"cmd_id": cmd_id, "ok": True, "at": now, "observed": {"via": "overlay"}}

        if cmd.verb == "point_at":
            gx, gy = mapping.to_global(cmd.args["x"], cmd.args["y"])
            ox, oy = self._to_overlay(gx, gy)
            await self.emit_ui(
                {
                    "type": "cursor.move",
                    "x": ox,
                    "y": oy,
                    "label": cmd.args.get("label") or "",
                    "state": "pointing",
                }
            )
            return {"cmd_id": cmd_id, "ok": True, "at": now, "observed": {"via": "overlay"}}

        # ---- Enforce Guide mode invariant ----
        if mode == "guide" and cmd.verb not in GUIDE_VERBS:
            return {"cmd_id": cmd_id, "ok": False, "error": "guide_mode: Guide never acts"}

        # ---- Non-input verbs ----
        if cmd.verb in ("say", "done", "note", "task", "inspect"):
            return {"cmd_id": cmd_id, "ok": True, "at": now, "observed": {"via": "noop"}}

        if cmd.verb == "wait":
            await asyncio.sleep(min(cmd.args.get("ms", 0), 10_000) / 1000.0)
            return {"cmd_id": cmd_id, "ok": True, "at": time.monotonic() - self._t0, "observed": {"via": "noop"}}

        # ---- Dry-run mode: animate L.U.N.A. cursor, inject nothing ----
        if mode == "dry-run":
            if "x" in cmd.args and "y" in cmd.args:
                gx, gy = mapping.to_global(cmd.args["x"], cmd.args["y"])
                ox, oy = self._to_overlay(gx, gy)
                await self.emit_ui(
                    {"type": "cursor.move", "x": ox, "y": oy, "label": f"Would {cmd.verb}", "state": "dry-run"}
                )
            elif "x1" in cmd.args and "y1" in cmd.args:
                gx, gy = mapping.to_global(cmd.args["x2"], cmd.args["y2"])
                ox, oy = self._to_overlay(gx, gy)
                await self.emit_ui({"type": "cursor.move", "x": ox, "y": oy, "label": "Would drag", "state": "dry-run"})
            return {"cmd_id": cmd_id, "ok": True, "at": now, "observed": {"via": "dry-run"}}

        # ---- Drive / Background acting ----
        if cmd.verb == "open":
            ok, opened_name, err = await asyncio.to_thread(_open_target, cmd.args.get("text") or cmd.args.get("target") or "")
            if not ok:
                return {"cmd_id": cmd_id, "ok": False, "error": err or "open_failed"}
            self.on_mutated()
            return {
                "cmd_id": cmd_id,
                "ok": True,
                "at": time.monotonic() - self._t0,
                "observed": {"via": "hid-events", "opened_app": opened_name or ""},
            }

        if self._backend is None:
            return {"cmd_id": cmd_id, "ok": False, "error": "no_input_backend"}

        hover_s = SPEED_HOVER_S.get(self.speed, 0.10)

        # Animate L.U.N.A.'s cursor smoothly before posting real input
        if "x" in cmd.args and "y" in cmd.args:
            gx, gy = mapping.to_global(cmd.args["x"], cmd.args["y"])
            ox, oy = self._to_overlay(gx, gy)
            await self.emit_ui({"type": "cursor.move", "x": ox, "y": oy, "label": cmd.verb.title(), "state": "working"})
            if hover_s > 0:
                await asyncio.sleep(hover_s)
            if cmd.verb in ("click", "double"):
                await self.emit_ui({"type": "cursor.click", "x": ox, "y": oy})
        elif cmd.verb == "drag":
            gx1, gy1 = mapping.to_global(cmd.args["x1"], cmd.args["y1"])
            gx2, gy2 = mapping.to_global(cmd.args["x2"], cmd.args["y2"])
            ox1, oy1 = self._to_overlay(gx1, gy1)
            ox2, oy2 = self._to_overlay(gx2, gy2)
            await self.emit_ui({"type": "cursor.move", "x": ox1, "y": oy1, "label": "Dragging", "state": "working"})
            if hover_s > 0:
                await asyncio.sleep(hover_s)
            await self.emit_ui({"type": "cursor.move", "x": ox2, "y": oy2, "label": "Dragging", "state": "working"})

        # Fast clipboard paste for longer plain typing lines
        if cmd.verb == "type":
            text = cmd.args.get("text", "")
            if len(text) > 25 and "\n" not in text and "\t" not in text and "\r" not in text:
                if await asyncio.to_thread(_set_clipboard_paste, self._backend, text):
                    self.on_mutated()
                    return {"cmd_id": cmd_id, "ok": True, "at": time.monotonic() - self._t0, "observed": {"via": "hid-events"}}

        try:
            events = plan_events(cmd, mapping, self.held)
            await asyncio.to_thread(self._post_all, events)
        except Exception as exc:
            self.release_all_sync()
            return {"cmd_id": cmd_id, "ok": False, "error": f"input_failed: {exc}"}

        self.on_mutated()
        return {"cmd_id": cmd_id, "ok": True, "at": time.monotonic() - self._t0, "observed": {"via": "hid-events"}}

    def _post_all(self, events) -> None:
        assert self._backend is not None
        for ev in events:
            self._backend.post(ev)

    def cursor_target_to_overlay(self, target: dict[str, Any], frame_w: int, frame_h: int) -> tuple[float, float]:
        mapping = Mapping(
            shot_w=max(1, frame_w),
            shot_h=max(1, frame_h),
            origin_x=self.display.x,
            origin_y=self.display.y,
            width_pt=self.display.width_pt,
            height_pt=self.display.height_pt,
            display_id=self.display.display_id,
        )
        gx, gy = mapping.to_global(target["x"], target["y"])
        return self._to_overlay(gx, gy)
