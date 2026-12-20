"""L.U.N.A. host client bridging Freefall Brain WS <-> Electron UI WS."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import secrets
import struct
import sys
import time
import uuid
from typing import Any

from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve as ws_serve
from websockets.exceptions import ConnectionClosed

from ..server import OWNER_APP_ROLE, OWNER_BRAIN_ROLE, owner_proof, ws_logger
from .capture import FrameSnapshot, ScreenCapturer, get_windows_displays
from .executor import LunaExecutor
from .input_guard import InputGuard
from .uia import query_uia

MEDIA_HEADER = struct.Struct(">BdI")
KIND_SCREEN = 1
KIND_AUDIO_IN = 2
KIND_VOICE_OUT = 3


def _new_id() -> str:
    return "evt_" + uuid.uuid4().hex[:20]


class LunaHost:
    """Connects to Freefall Brain with mutual HMAC auth and serves Electron UI."""

    def __init__(
        self,
        brain_url: str,
        ui_port: int,
        *,
        owner_token: str | None = None,
        ui_token: str | None = None,
        mode: str = "guide",
        speed: str = "balanced",
        drive_consent: bool = True,
        confirmations: bool = True,
        enable_hooks: bool = True,
        enable_capture: bool = True,
    ) -> None:
        self.brain_url = brain_url
        self.ui_port = ui_port
        self.owner_token = owner_token
        self.ui_token = ui_token
        self.mode = mode
        self.speed = speed
        self.drive_consent = drive_consent
        self.confirmations = confirmations
        self.enable_hooks = enable_hooks
        self.enable_capture = enable_capture

        displays = get_windows_displays() if sys.platform == "win32" else []
        if not displays:
            from ..types import DisplayGeometry

            displays = [DisplayGeometry(1, 0.0, 0.0, 1920.0, 1080.0, 1.0, True)]
        self.display = displays[0]
        self.displays = displays

        self.brain_ws = None
        self.session_id: str | None = None
        self.label = "Listening"
        self.last_task_text = ""
        self.live_on = False
        self._live_wanted = False
        self._live_provider: str | None = None
        self._live_speak = True
        self.audio_seq = 0
        self._t0 = time.monotonic()
        self._last_frame_w = 1280
        self._last_frame_h = 720
        self._last_confirm_target: tuple[float, float] | None = None
        self._ui_clients: set[Any] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event = asyncio.Event()

        self.capturer = ScreenCapturer(
            self.display,
            self._on_frame,
            speed=self.speed,
        )
        self.executor = LunaExecutor(
            self.display,
            self.broadcast_ui,
            self._on_mutated,
            speed=self.speed,
        )
        self.guard = InputGuard(
            on_single_esc=self._schedule_single_esc,
            on_double_esc=self._schedule_double_esc,
            on_user_yield=self._schedule_user_yield,
            is_driving=lambda: self.mode == "drive" and self.label in ("Working", "Thinking"),
        )

    def _ts(self) -> float:
        return round(time.monotonic() - self._t0, 4)

    def _on_mutated(self) -> None:
        self.capturer.trigger_burst()

    # ---- Guard thread -> asyncio loop bridges ----
    def _schedule_single_esc(self) -> None:
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: asyncio.create_task(self._handle_single_esc()))

    def _schedule_double_esc(self) -> None:
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: asyncio.create_task(self._handle_double_esc()))

    def _schedule_user_yield(self, reason: str) -> None:
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: asyncio.create_task(self._handle_user_yield(reason)))

    async def _handle_single_esc(self) -> None:
        await self.broadcast_ui({"type": "draw.clear"})
        await self._send_brain("draw.event", {"kind": "cleared", "by": "user"})

    async def _handle_double_esc(self) -> None:
        released = self.executor.release_all_sync()
        await self.broadcast_ui({"type": "draw.clear"})
        await self.broadcast_ui({"type": "stopped", "reason": "escape"})
        await self._send_brain(
            "computer.input.nack",
            {"scope": "escape", "cmd_ids": [], "released": released},
        )

    async def _handle_user_yield(self, reason: str) -> None:
        released = self.executor.release_all_sync()
        await self._send_brain(
            "computer.input.nack",
            {"scope": "user", "cmd_ids": [], "released": released},
        )
        await self.broadcast_ui(
            {
                "type": "yield.paused",
                "reason": reason,
                "task": self.last_task_text,
            }
        )

    # ---- Brain communication ----
    async def _send_brain(self, event_type: str, data: dict[str, Any]) -> None:
        if self.brain_ws is None:
            return
        env = {
            "type": event_type,
            "id": _new_id(),
            "session": self.session_id,
            "ts": self._ts(),
            "data": data,
        }
        try:
            await self.brain_ws.send(json.dumps(env))
        except Exception:
            pass

    async def _on_frame(self, snap: FrameSnapshot) -> None:
        self._last_frame_w = snap.width
        self._last_frame_h = snap.height
        if self.brain_ws is None:
            return
        try:
            header = MEDIA_HEADER.pack(KIND_SCREEN, snap.sent_ts, snap.seq)
            await self.brain_ws.send(header + snap.jpeg)
            await self._send_brain(
                "media.frame.meta",
                {
                    "seq": snap.seq,
                    "width": snap.width,
                    "height": snap.height,
                    "display": snap.display.display_id,
                    "scale": snap.display.scale,
                    "captured": snap.captured_ts,
                    "changed_rect": [],
                },
            )
        except Exception:
            pass

    # ---- UI WebSocket server ----
    async def broadcast_ui(self, msg: dict[str, Any]) -> None:
        if not self._ui_clients:
            return
        raw = json.dumps(msg)
        dead = []
        for ws in list(self._ui_clients):
            try:
                await ws.send(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ui_clients.discard(ws)

    async def broadcast_ui_bytes(self, payload: bytes) -> None:
        if not self._ui_clients:
            return
        dead = []
        for ws in list(self._ui_clients):
            try:
                await ws.send(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ui_clients.discard(ws)

    async def _handle_ui_client(self, ws) -> None:
        # Optional token auth for local UI bridge
        if self.ui_token:
            try:
                auth_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                auth_msg = json.loads(auth_raw)
                presented = auth_msg.get("token") if isinstance(auth_msg, dict) else None
                if not isinstance(presented, str) or not hmac.compare_digest(presented, self.ui_token):
                    await ws.close(1008, "unauthorized")
                    return
            except Exception:
                await ws.close(1008, "auth failed")
                return

        self._ui_clients.add(ws)
        await ws.send(
            json.dumps(
                {
                    "type": "session.ready",
                    "session": self.session_id,
                    "mode": self.mode,
                    "speed": self.speed,
                    "label": self.label,
                    "live": self.live_on,
                    "confirmations": self.confirmations,
                    "display": {
                        "id": self.display.display_id,
                        "x": self.display.x,
                        "y": self.display.y,
                        "width_pt": self.display.width_pt,
                        "height_pt": self.display.height_pt,
                        "scale": self.display.scale,
                    },
                }
            )
        )
        try:
            async for msg in ws:
                if isinstance(msg, bytes):
                    # Binary PCM16 24kHz mono mic audio -> Brain Kind 2
                    if self.brain_ws is not None and len(msg) > 0:
                        self.audio_seq += 1
                        hdr = MEDIA_HEADER.pack(KIND_AUDIO_IN, self._ts(), self.audio_seq)
                        await self.brain_ws.send(hdr + msg)
                    continue
                try:
                    data = json.loads(msg)
                except Exception:
                    continue
                await self._handle_ui_command(data)
        except ConnectionClosed:
            pass
        finally:
            self._ui_clients.discard(ws)

    async def _handle_ui_command(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "text.send":
            text = str(msg.get("text") or "").strip()
            if not text:
                return
            self.last_task_text = text
            self.guard.reset_mouse_anchor()
            await self._send_brain("input.text.append", {"text": text})
        elif kind == "text.steer":
            text = str(msg.get("text") or "").strip()
            if not text:
                return
            self.last_task_text = text
            await self._send_brain("input.steer", {"text": text})
        elif kind == "mode.set":
            new_mode = msg.get("mode")
            if new_mode in ("dry-run", "background", "drive", "guide"):
                self.mode = new_mode
                await self.broadcast_ui({"type": "mode.updated", "mode": self.mode})
                # Re-sync mode cleanly by reconnecting session if needed
                await self._reconnect_brain()
        elif kind == "speed.set":
            spd = msg.get("speed")
            if spd in ("deliberate", "balanced", "fast"):
                self.speed = spd
                self.capturer.set_speed(spd)
                self.executor.set_speed(spd)
                await self.broadcast_ui({"type": "speed.updated", "speed": self.speed})
        elif kind == "drive.consent":
            self.drive_consent = bool(msg.get("consent"))
            await self._send_brain("client.state", {"held": [], "drive_consent": self.drive_consent})
        elif kind == "confirmations.set":
            self.confirmations = bool(msg.get("confirmations"))
            await self.broadcast_ui({"type": "confirmations.updated", "confirmations": self.confirmations})
            await self._reconnect_brain()
        elif kind == "live.start":
            self._live_wanted = True
            self._live_provider = msg.get("provider")
            self._live_speak = bool(msg.get("speak", True))
            await self._send_brain(
                "live.start",
                {
                    "provider": self._live_provider,
                    "speak": self._live_speak,
                },
            )
        elif kind == "live.stop":
            self._live_wanted = False
            await self._send_brain("live.stop", {})
        elif kind == "audio.end":
            await self._send_brain("input.audio.end", {})
        elif kind == "confirm.reply":
            await self._send_brain(
                "confirm.reply",
                {
                    "confirm_id": msg["confirm_id"],
                    "approved": bool(msg.get("approved")),
                },
            )
        elif kind == "draw.clear":
            await self.broadcast_ui({"type": "draw.clear"})
            await self._send_brain("draw.event", {"kind": "cleared", "by": "user"})
        elif kind == "stop":
            released = self.executor.release_all_sync()
            await self._send_brain(
                "computer.input.nack",
                {"scope": "escape", "cmd_ids": [], "released": released},
            )
            await self.broadcast_ui({"type": "stopped", "reason": "user"})
        elif kind == "resume":
            text = str(msg.get("text") or self.last_task_text).strip()
            if text:
                self.guard.reset_mouse_anchor()
                await self._send_brain("input.text.append", {"text": text})
        elif kind == "ping":
            await self.broadcast_ui({"type": "pong"})

    # ---- Brain message loop ----
    async def _connect_and_create(self) -> None:
        ws = await ws_connect(self.brain_url, max_size=16 << 20)
        nonce = secrets.token_hex(32)
        payload: dict[str, Any] = {
            "client": "luna-desktop/0.1",
            "platform": "windows",
            "modes": ["dry-run", "background", "drive", "guide"],
            "mode": self.mode,
            "input_backend": "sendinput",
            "drive_consent": self.drive_consent,
            "confirmations": self.confirmations,
            "capabilities": ["ax.query", "live", "voice.out", "draw"],
            "displays": [
                {
                    "id": d.display_id,
                    "width_pt": d.width_pt,
                    "height_pt": d.height_pt,
                    "scale": d.scale,
                    "origin": [d.x, d.y],
                }
                for d in self.displays
            ],
        }
        if self.owner_token:
            payload["owner_nonce"] = nonce
            payload["owner_proof"] = owner_proof(self.owner_token, OWNER_APP_ROLE, nonce)

        env = {
            "type": "session.create",
            "id": _new_id(),
            "session": None,
            "ts": self._ts(),
            "data": payload,
        }
        await ws.send(json.dumps(env))
        raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
        reply = json.loads(raw)
        if reply.get("type") != "session.created":
            await ws.close()
            raise RuntimeError(f"Expected session.created, got {reply.get('type')}")
        d = reply.get("data") or {}
        if self.owner_token:
            expected = owner_proof(self.owner_token, OWNER_BRAIN_ROLE, nonce)
            got = d.get("owner_proof")
            if not isinstance(got, str) or not hmac.compare_digest(got, expected):
                await ws.close()
                raise RuntimeError("Brain failed mutual HMAC owner proof check")
        self.brain_ws = ws
        self.session_id = d.get("session") or reply.get("session")
        await self.broadcast_ui(
            {
                "type": "session.ready",
                "session": self.session_id,
                "mode": self.mode,
                "speed": self.speed,
                "label": self.label,
                "provider": d.get("provider"),
                "decider": d.get("decider"),
                "stt": d.get("stt"),
                "live": self.live_on,
                "confirmations": self.confirmations,
                "display": {
                    "id": self.display.display_id,
                    "x": self.display.x,
                    "y": self.display.y,
                    "width_pt": self.display.width_pt,
                    "height_pt": self.display.height_pt,
                    "scale": self.display.scale,
                },
            }
        )
        if self.enable_capture:
            await self.capturer.capture_now(force=True)
        if self._live_wanted:
            await self._send_brain(
                "live.start",
                {"provider": self._live_provider, "speak": self._live_speak},
            )

    async def _reconnect_brain(self) -> None:
        old = self.brain_ws
        self.brain_ws = None
        if old is not None:
            try:
                await old.close()
            except Exception:
                pass

    async def _handle_brain_message(self, msg: Any) -> None:
        if isinstance(msg, bytes):
            if len(msg) > MEDIA_HEADER.size:
                kind, _ts, _seq = MEDIA_HEADER.unpack_from(msg)
                if kind == KIND_VOICE_OUT:
                    # Forward raw PCM16 24kHz audio straight to Electron speaker AudioWorklet
                    await self.broadcast_ui_bytes(msg[MEDIA_HEADER.size :])
            return

        event = json.loads(msg)
        etype = event.get("type")
        d = event.get("data") or {}

        if etype == "computer.label.updated":
            self.label = str(d.get("label") or "Listening")
            await self.broadcast_ui({"type": "label", "label": self.label})
        elif etype == "computer.safety.started":
            target = d.get("target")
            if isinstance(target, dict) and "x" in target and "y" in target:
                ox, oy = self.executor.cursor_target_to_overlay(target, self._last_frame_w, self._last_frame_h)
                self._last_confirm_target = (ox, oy)
                await self.broadcast_ui(
                    {"type": "cursor.move", "x": ox, "y": oy, "label": "Checking...", "state": "thinking"}
                )
        elif etype == "computer.safety.finished":
            if d.get("withdrawn"):
                await self.broadcast_ui({"type": "cursor.withdraw"})
        elif etype == "computer.commands":
            results = []
            for item in d.get("cmds") or []:
                res = await self.executor.execute_item(item, self._last_frame_w, self._last_frame_h, self.mode)
                results.append(res)
            await self._send_brain("computer.command.results", {"results": results})
        elif etype == "confirm.request":
            anchor = self._last_confirm_target or (
                self.display.width_pt / max(1.0, self.display.scale) / 2,
                self.display.height_pt / max(1.0, self.display.scale) / 2,
            )
            await self.broadcast_ui(
                {
                    "type": "confirm.request",
                    "confirm_id": d.get("confirm_id"),
                    "summary": d.get("summary") or "Confirm action",
                    "countdown_s": d.get("countdown_s") or 60,
                    "x": anchor[0],
                    "y": anchor[1],
                }
            )
        elif etype == "ax.query":
            res = await query_uia(self.display, self._last_frame_w, self._last_frame_h)
            res["query_id"] = d["query_id"]
            await self._send_brain("ax.result", res)
        elif etype == "say":
            await self.broadcast_ui({"type": "say", "text": d.get("text") or ""})
        elif etype == "task.updated":
            await self.broadcast_ui({"type": "task.updated", "task": d})
        elif etype == "error":
            await self.broadcast_ui(
                {"type": "error", "code": d.get("code") or "error", "message": d.get("message") or ""}
            )
        elif etype == "live.state":
            self.live_on = bool(d.get("on"))
            if not self.live_on and d.get("error"):
                print(f"live.state off error={d.get('error')}", file=sys.stderr, flush=True)
                self._live_wanted = False
            else:
                print(f"live.state on={self.live_on} provider={d.get('provider')}", file=sys.stderr, flush=True)
            await self.broadcast_ui({"type": "live.state", **d})
        elif etype == "live.transcript":
            await self.broadcast_ui({"type": "live.transcript", **d})
        elif etype == "live.activity":
            await self.broadcast_ui({"type": "live.activity", **d})
        elif etype == "ink.draw":
            await self.broadcast_ui({"type": "ink.draw", **d})

    async def _brain_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self._connect_and_create()
                ws = self.brain_ws
                assert ws is not None
                async for msg in ws:
                    await self._handle_brain_message(msg)
            except asyncio.CancelledError:
                break
            except ConnectionClosed:
                pass
            except Exception as exc:
                await self.broadcast_ui({"type": "error", "code": "brain_conn", "message": str(exc)[:200]})
            finally:
                self.brain_ws = None
            if not self._stop_event.is_set():
                await asyncio.sleep(0.35)

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self.enable_hooks:
            self.guard.start()
        if self.enable_capture:
            self.capturer.start()

        brain_task = asyncio.create_task(self._brain_loop())
        try:
            async with ws_serve(self._handle_ui_client, "127.0.0.1", self.ui_port, max_size=16 << 20, logger=ws_logger()):
                await self._stop_event.wait()
        finally:
            self._stop_event.set()
            brain_task.cancel()
            await asyncio.gather(brain_task, return_exceptions=True)
            await self.capturer.stop()
            await self._reconnect_brain()
            self.guard.stop()

    def stop(self) -> None:
        self._stop_event.set()


async def run_host(**kwargs) -> None:
    host = LunaHost(**kwargs)
    await host.run()
