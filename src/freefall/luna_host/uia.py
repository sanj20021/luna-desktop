"""Best-effort Windows UIAutomation walker for Live Mode & element grounding.

Strictly skips password fields (IsPassword == True) and enforces a short time
budget so custom GPU-rendered apps like DAWs never stall capture or tool calls.
"""

from __future__ import annotations

import asyncio
import ctypes
import sys
import time
from typing import Any

from ..types import DisplayGeometry

CONTROL_TYPE_ROLE: dict[int, str] = {
    50000: "button",
    50002: "checkbox",
    50003: "combobox",
    50004: "field",
    50005: "link",
    50006: "image",
    50007: "listitem",
    50011: "menuitem",
    50013: "radio",
    50015: "slider",
    50019: "tab",
    50020: "statictext",
    50024: "treeitem",
    50029: "cell",
    50030: "document",
    50031: "splitbutton",
}

MAX_ELEMENTS = 150
BUDGET_S = 0.15


def _safe_str(val: Any) -> str | None:
    if not isinstance(val, str):
        return None
    s = " ".join(val.split())[:120]
    return s or None


def _query_sync(
    display: DisplayGeometry,
    frame_w: int,
    frame_h: int,
    target_app: str | None = None,
) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"app": target_app, "elements": [], "windows": [], "frame": [frame_w, frame_h]}
    deadline = time.monotonic() + BUDGET_S
    elements: list[dict[str, Any]] = []
    windows: list[list[int]] = []
    app_name: str | None = target_app

    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return {"app": app_name, "elements": [], "windows": [], "frame": [frame_w, frame_h]}

            uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
            uia = comtypes.client.CreateObject(
                "{ff48dba4-60ef-4201-aa87-54103eef594e}",
                interface=uia_mod.IUIAutomation,
            )
            root = uia.ElementFromHandle(hwnd)
            if root is None:
                return {"app": app_name, "elements": [], "windows": [], "frame": [frame_w, frame_h]}

            if not app_name:
                app_name = _safe_str(root.CurrentName)

            rect = root.CurrentBoundingRectangle
            sx = frame_w / max(1.0, display.width_pt)
            sy = frame_h / max(1.0, display.height_pt)

            def to_frame(l: float, t: float, r: float, b: float) -> tuple[int, int, int, int] | None:
                x = round((l - display.x) * sx)
                y = round((t - display.y) * sy)
                w = round((r - l) * sx)
                h = round((b - t) * sy)
                if w <= 2 or h <= 2:
                    return None
                if x + w <= 0 or y + h <= 0 or x >= frame_w or y >= frame_h:
                    return None
                x1, y1 = max(0, x), max(0, y)
                x2, y2 = min(frame_w, x + w), min(frame_h, y + h)
                if x2 - x1 <= 2 or y2 - y1 <= 2:
                    return None
                return x1, y1, x2 - x1, y2 - y1

            win_box = to_frame(rect.left, rect.top, rect.right, rect.bottom)
            if win_box:
                windows.append(list(win_box))

            cond = uia.CreatePropertyCondition(30022, False)  # UIA_IsOffscreenPropertyId == False
            found = root.FindAll(uia_mod.TreeScope_Descendants, cond)
            count = int(found.Length) if found else 0
            for i in range(min(count, 400)):
                if time.monotonic() > deadline or len(elements) >= MAX_ELEMENTS:
                    break
                try:
                    el = found.GetElement(i)
                    if bool(el.CurrentIsPassword):
                        continue
                    ctype = int(el.CurrentControlType)
                    role = CONTROL_TYPE_ROLE.get(ctype)
                    if role is None:
                        continue
                    er = el.CurrentBoundingRectangle
                    box = to_frame(er.left, er.top, er.right, er.bottom)
                    if box is None:
                        continue
                    title = _safe_str(el.CurrentName)
                    if not title and role == "statictext":
                        continue
                    item: dict[str, Any] = {
                        "role": role,
                        "x": box[0],
                        "y": box[1],
                        "w": box[2],
                        "h": box[3],
                    }
                    if title:
                        item["title"] = title
                    elements.append(item)
                except Exception:
                    continue

            # Also scan Windows taskbar so pinned apps (Chrome, Ableton, etc.) resolve in Live mode
            if time.monotonic() < deadline and len(elements) < MAX_ELEMENTS:
                try:
                    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
                    user32.FindWindowW.restype = ctypes.c_void_p
                    tray_hwnd = user32.FindWindowW("Shell_TrayWnd", None)
                    if tray_hwnd and tray_hwnd != hwnd:
                        tray_root = uia.ElementFromHandle(tray_hwnd)
                        if tray_root is not None:
                            tray_found = tray_root.FindAll(uia_mod.TreeScope_Descendants, cond)
                            tray_count = int(tray_found.Length) if tray_found else 0
                            added = 0
                            for i in range(min(tray_count, 80)):
                                if time.monotonic() > deadline or added >= 30 or len(elements) >= MAX_ELEMENTS:
                                    break
                                try:
                                    el = tray_found.GetElement(i)
                                    ctype = int(el.CurrentControlType)
                                    role = CONTROL_TYPE_ROLE.get(ctype)
                                    if role is None:
                                        continue
                                    er = el.CurrentBoundingRectangle
                                    box = to_frame(er.left, er.top, er.right, er.bottom)
                                    if box is None:
                                        continue
                                    title = _safe_str(el.CurrentName)
                                    if not title:
                                        continue
                                    elements.append(
                                        {"role": role, "title": title, "x": box[0], "y": box[1], "w": box[2], "h": box[3]}
                                    )
                                    added += 1
                                except Exception:
                                    continue
                except Exception:
                    pass
        finally:
            comtypes.CoUninitialize()
    except Exception:
        pass

    return {
        "app": app_name,
        "elements": elements,
        "windows": windows,
        "frame": [frame_w, frame_h],
    }


async def query_uia(
    display: DisplayGeometry,
    frame_w: int,
    frame_h: int,
    target_app: str | None = None,
) -> dict[str, Any]:
    return await asyncio.to_thread(_query_sync, display, frame_w, frame_h, target_app)
