"""End-to-end loopback integration test for L.U.N.A. Windows host <-> Freefall Brain."""

from __future__ import annotations

import asyncio
import json
import secrets
import socket
import struct
from io import BytesIO

from PIL import Image
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve as ws_serve

from freefall.config import Config
from freefall.luna_host.client import LunaHost
from freefall.luna_host.executor import LunaExecutor
from freefall.server import Hub
from freefall.types import DisplayGeometry


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _jpeg(w: int = 640, h: int = 360) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (w, h), "navy").save(buf, "JPEG")
    return buf.getvalue()


def test_executor_guide_mode_draws_and_refuses_acting():
    events: list[dict] = []

    async def emit_ui(msg: dict) -> None:
        events.append(msg)

    async def run():
        ex = LunaExecutor(
            DisplayGeometry(1, 0.0, 0.0, 1920.0, 1080.0, 1.5, True),
            emit_ui,
            lambda: None,
            speed="balanced",
        )
        # Draw circle scaled from 1280x720 -> 1920x1080 physical -> /1.5 = 1280x720 DIPs
        r1 = await ex.execute_item(
            {"cmd_id": "c_1", "line": 'circle 640 360 30 "Reverb Knob" color=cyan', "mode": "guide"},
            1280,
            720,
            "guide",
        )
        # Answer card
        r2 = await ex.execute_item(
            {"cmd_id": "c_2", "line": 'answer "## Sidechain\\nLower the threshold."', "mode": "guide"},
            1280,
            720,
            "guide",
        )
        # Point overlay cursor
        r3 = await ex.execute_item(
            {"cmd_id": "c_3", "line": 'point 320 180 "Mixer Tab"', "mode": "guide"},
            1280,
            720,
            "guide",
        )
        # Mutating action MUST be refused in Guide mode
        r4 = await ex.execute_item(
            {"cmd_id": "c_4", "line": "click 100 100", "mode": "guide"},
            1280,
            720,
            "guide",
        )
        return r1, r2, r3, r4

    r1, r2, r3, r4 = asyncio.run(run())
    assert r1["ok"] is True and r1["observed"]["via"] == "overlay"
    assert r2["ok"] is True and r2["observed"]["via"] == "overlay"
    assert r3["ok"] is True and r3["observed"]["via"] == "overlay"
    assert r4["ok"] is False and "guide_mode" in r4["error"]

    assert events[0]["type"] == "draw.command"
    assert events[0]["data"]["shape"] == "circle"
    assert events[0]["data"]["label"] == "Reverb Knob"
    assert events[1]["type"] == "draw.command"
    assert events[1]["data"]["shape"] == "answer"
    assert events[2]["type"] == "cursor.move"
    assert events[2]["state"] == "pointing"


def test_luna_host_mutual_hmac_handshake_and_ui_bridge(monkeypatch):
    import brain_host

    brain_host.as_brain_host(monkeypatch, "windows")

    async def run():
        brain_port = _free_port()
        ui_port = _free_port()
        owner_token = secrets.token_hex(32)
        ui_token = secrets.token_hex(32)

        cfg = Config(provider="fake:demo", decider="local", stt="fake:search")
        hub = Hub(cfg, owner_token=owner_token)
        host = LunaHost(
            brain_url=f"ws://127.0.0.1:{brain_port}/v1/session",
            ui_port=ui_port,
            owner_token=owner_token,
            ui_token=ui_token,
            mode="dry-run",
            speed="fast",
            drive_consent=False,
            enable_hooks=False,
            enable_capture=False,
        )

        async with ws_serve(hub.websocket, "127.0.0.1", brain_port):
            host_task = asyncio.create_task(host.run())
            try:
                # Wait briefly for UI server & Brain handshake
                for _ in range(40):
                    if host.session_id is not None:
                        break
                    await asyncio.sleep(0.05)
                assert host.session_id is not None, "LunaHost did not complete mutual HMAC handshake"

                # Push one frame into Brain through host
                hdr = struct.pack(">BdI", 1, 0.1, 1)
                await host.brain_ws.send(hdr + _jpeg())
                await host._send_brain(
                    "media.frame.meta",
                    {"seq": 1, "width": 640, "height": 360, "display": 1, "scale": 1.0, "changed_rect": []},
                )

                # Connect as Electron UI client with LUNA_UI_TOKEN
                async with ws_connect(f"ws://127.0.0.1:{ui_port}") as ui:
                    await ui.send(json.dumps({"token": ui_token}))
                    ready = json.loads(await asyncio.wait_for(ui.recv(), timeout=5.0))
                    assert ready["type"] == "session.ready"
                    assert ready["mode"] == "dry-run"
                    assert ready["session"] == host.session_id

                    # Send a dry-run task and verify cursor/label events stream back
                    await ui.send(json.dumps({"type": "text.send", "text": "show me a dry run"}))
                    seen_types = set()
                    async with asyncio.timeout(8.0):
                        while True:
                            ev = json.loads(await ui.recv())
                            seen_types.add(ev["type"])
                            if ev["type"] == "task.updated" and ev["task"]["state"] in ("done", "stopped"):
                                break
                    assert "label" in seen_types
                    assert "task.updated" in seen_types
            finally:
                host.stop()
                await asyncio.wait_for(host_task, timeout=5.0)

    asyncio.run(run())


def test_open_using_routes_to_planner_and_gmail_fallback(monkeypatch):
    from freefall import instant
    from freefall.luna_host import executor as exec_mod

    assert instant.match("open gmail using chrome", platform="windows") is None
    assert instant.match("open youtube via edge", platform="windows") is None

    opened: list[str] = []
    monkeypatch.setattr(exec_mod, "_find_windows_app", lambda _name: None)
    monkeypatch.setattr(exec_mod.webbrowser, "open", lambda url: opened.append(url) or True)
    ok, target, err = exec_mod._open_target("gmail")
    assert ok is True and err is None
    assert target == "https://mail.google.com"
    assert opened == ["https://mail.google.com"]
