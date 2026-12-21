"""Automated regression tests for L.U.N.A. false completion and delegation bugs."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace

from PIL import Image

from freefall.act.events import HeldState, OSEvent
from freefall.act.executor import ExecResult
from freefall.brain.loop import Brain, BrainConfig
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import model_space
from freefall.config import load_config
from freefall.decide.local import LocalDecider
from freefall.live.agent import LiveAgent
from freefall.live.resolve import Resolver
from freefall.providers.base import Message
from freefall.providers.openai_compatible import create as create_openai_compat
from freefall.safety.gate import SafetyGate
from freefall.safety.killswitch import KillSwitch
from freefall.tasks import TaskStore
from freefall.types import DisplayGeometry, Frame


def _frame(color: str = "black", seq: int = 1, w: int = 1280, h: int = 720, changed: bool = True) -> Frame:
    buf = BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return Frame(
        buf.getvalue(),
        w,
        h,
        0.0,
        changed=changed,
        seq=seq,
        display=DisplayGeometry(1, 0, 0, w, h, 1.0, True),
    )


class _DummyBackend:
    full_duplex = False

    def __init__(self) -> None:
        self.sent_text: list[str] = []

    async def send_text(self, text: str) -> None:
        self.sent_text.append(text)

    async def close(self) -> None:
        pass


class _FakeSession:
    def __init__(self, ring: FrameRing, mode: str = "drive") -> None:
        self.ring = ring
        self.mode = mode
        self.clock = SessionClock()
        self.job: asyncio.Task | None = None
        self.tasks = TaskStore()
        self.events: list[tuple[str, dict]] = []

    @contextmanager
    def live_turn(self):
        yield True

    async def live_act(self, lines):
        return [f"{line} (ok)" for line in lines]

    async def emit(self, kind: str, **data) -> None:
        self.events.append((kind, data))

    async def start(self, text: str, user: bool = False):
        t = self.tasks.add(text, activate=True)

        async def _work():
            await asyncio.sleep(0.25)
            self.tasks.note("done cleanly", t.id)
            self.tasks.done(t.id)

        self.job = asyncio.create_task(_work())
        return {"task_id": t.id, "state": "active", "title": t.title}

    def describe(self, t):
        if t is None:
            return {"state": "unknown", "notes": []}
        return {"task_id": t.id, "state": t.status, "notes": list(self.tasks.notes(t.id))}


def test_tool_check_refuses_offline_local_decider():
    ring = FrameRing(4)
    ring.push(_frame("black", seq=1), seq=1)
    agent = LiveAgent(_FakeSession(ring), _DummyBackend(), None, LocalDecider())
    res = asyncio.run(agent.tool_check("Did the email send?"))
    assert res["ok"] is False
    assert "offline decider" in res["error"]


def test_tool_task_delegate_watcher_survives_cancel_tools_and_marks_not_completed():
    async def go():
        ring = FrameRing(4)
        ring.push(_frame("black", seq=1), seq=1)
        session = _FakeSession(ring)
        backend = _DummyBackend()
        agent = LiveAgent(session, backend, None, LocalDecider())
        res = await agent.tool_task("delegate", "delete the intro section in Ableton")
        assert res["ok"] is True
        assert res["started"] is True
        assert res["completed"] is False
        assert "Do NOT say it is done" in res["note"]

        # Simulate barge-in cancelling active action tools
        agent.cancel_tools()
        assert len(agent._delegate_watchers) == 1

        # Watcher completes and notifies backend
        await asyncio.gather(*list(agent._delegate_watchers))
        assert any("ended" in msg for msg in backend.sent_text)

    asyncio.run(go())


def test_tool_act_reports_screen_changed_truthfully():
    async def go():
        ring = FrameRing(4)
        ring.push(_frame("black", seq=1, changed=True), seq=1)
        session = _FakeSession(ring, mode="drive")
        agent = LiveAgent(session, _DummyBackend(), None, LocalDecider())

        # No frame changes after press
        res_no = await agent.tool_act(["press enter"])
        assert res_no["ok"] is True
        assert res_no["screen_changed"] is False
        assert "warning" in res_no

        # Frame changes during action
        async def _act_with_change(lines):
            ring.push(_frame("white", seq=2, changed=True), seq=2)
            return [f"{line} (ok)" for line in lines]

        session.live_act = _act_with_change
        res_yes = await agent.tool_act(["press space"])
        assert res_yes["ok"] is True
        assert res_yes["screen_changed"] is True
        assert "warning" not in res_yes

    asyncio.run(go())


def test_resolver_logs_grounder_exception_and_returns_none(capsys):
    class FailingGrounder:
        name = "test:boom"

        async def locate(self, target, frame):
            raise RuntimeError("rate limited 429")

    ring = FrameRing(2)
    ring.push(_frame("black", seq=1), seq=1)
    resolver = Resolver(None, FailingGrounder(), ring.newest, chooser=None)
    found = asyncio.run(resolver.find("Kick Pad", wait_s=0.0))
    assert found is None
    err = capsys.readouterr().err
    assert "resolver grounder (test:boom) error" in err
    assert "rate limited 429" in err
    assert "resolver miss" in err


class _ScriptedNamedProvider:
    coordinate_space = "pixels"
    timing = None

    def __init__(self, name: str, scripts: list[str]) -> None:
        self.name = name
        self.scripts = list(scripts)
        self.calls: list[list[Message]] = []

    async def stream(self, messages, *, images=(), max_tokens=600):
        self.calls.append(list(messages))
        text = self.scripts.pop(0) if self.scripts else 'done "fallback"\n'
        for line in text.splitlines(True):
            yield line


class _NoopExecutor:
    def __init__(self, clock: SessionClock) -> None:
        self.clock = clock
        self.ran: list[str] = []
        self.held = HeldState()

    async def execute(self, cmd, frame):
        self.ran.append(cmd.raw)
        return ExecResult(cmd, posted_t=self.clock.now())

    def release_all(self) -> list[OSEvent]:
        return []


def test_brain_refuses_zero_action_done_once_with_local_decider():
    ring = FrameRing(4)
    ring.push(_frame("black", seq=1, changed=True), seq=1)
    clock = SessionClock()
    provider = _ScriptedNamedProvider("ollama:test-vl", ['done "all set"\n', 'done "confirmed already set"\n'])
    decider = LocalDecider()
    brain = Brain(
        provider=provider,
        decider=decider,
        ring=ring,
        executor=_NoopExecutor(clock),
        clock=clock,
        tasks=TaskStore(),
        gate=SafetyGate(decider, live=False),
        killswitch=KillSwitch(),
        printer=lambda _: None,
        config=BrainConfig(dry_run=False, verify_done=True, max_turns=3, app_response_timeout_s=0.05),
    )
    res = asyncio.run(brain.run("Click the send button"))
    assert res.status == "done", f"unexpected status={res.status} error={res.error}"
    assert res.turns == 2
    assert "without running any action" in provider.calls[1][1].content


def test_brain_settle_reports_no_change_for_drag_and_type():
    async def go():
        ring = FrameRing(4)
        ring.push(_frame("black", seq=1, changed=True), seq=1)
        clock = SessionClock()
        decider = LocalDecider()
        brain = Brain(
            provider=_ScriptedNamedProvider("ollama:test-vl", []),
            decider=decider,
            ring=ring,
            executor=_NoopExecutor(clock),
            clock=clock,
            tasks=TaskStore(),
            gate=SafetyGate(decider, live=False),
            killswitch=KillSwitch(),
            printer=lambda _: None,
            config=BrainConfig(dry_run=False, verify_done=True, max_turns=3, app_response_timeout_s=0.05),
        )
        from freefall.commands import parse_line

        for line in ("drag 100 100 300 100", 'type "hello"', "press ctrl+s"):
            brain.feedback.clear()
            brain._last_dispatch_t = clock.now()
            brain._changes_at_mutation = ring.changes
            brain._seq_at_mutation = ring.seq
            brain._last_mutating_cmd = parse_line(line, width=1280, height=720)
            no_change = await brain._settle()
            assert no_change is True, f"expected no_change=True for {line}"
            assert brain.feedback and "No visible screen change" in brain.feedback[0]

    asyncio.run(go())


def test_qwen3_vl_uses_norm1000_and_ollama_think_off():
    assert model_space("qwen3-vl:8b") == "norm1000"
    cfg = load_config()
    p = create_openai_compat("qwen3-vl:8b", cfg, vendor="ollama")
    assert p.coordinate_space == "norm1000"
    assert p.think_off is True
