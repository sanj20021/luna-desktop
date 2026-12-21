import React, { useEffect, useRef, useState } from "react";
import {
  Eraser,
  Mic,
  MicOff,
  Play,
  Radio,
  Send,
  Settings,
  Square,
  X,
} from "lucide-react";
import { LunaMicStreamer, LunaSpeechSynth, LunaVoicePlayer } from "../shared/audio";
import type { HostBridgeInfo, LunaMode, LunaSettings, LunaSpeed, SecretUpdate } from "../shared/types";
import { LunaOrb } from "./LunaOrb";
import { SettingsDrawer } from "./SettingsDrawer";

const MODE_META: Record<LunaMode, { label: string; hint: string }> = {
  guide: { label: "Guide", hint: "Teach, circle and explain, never clicks" },
  drive: { label: "Drive", hint: "Moves mouse, drags knobs & types" },
  background: { label: "Bg", hint: "Acts inside target app" },
  "dry-run": { label: "Dry", hint: "Shows plan without acting" },
};

export const PillApp: React.FC = () => {
  const [settings, setSettings] = useState<LunaSettings | null>(null);
  const [mode, setMode] = useState<LunaMode>("guide");
  const [speed, setSpeed] = useState<LunaSpeed>("balanced");
  const [label, setLabel] = useState("Starting...");
  const [connected, setConnected] = useState(false);
  const [liveOn, setLiveOn] = useState(false);
  const [micOn, setMicOn] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [input, setInput] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [pausedTask, setPausedTask] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [fullIndependence, setFullIndependence] = useState(false);
  const [activeProvider, setActiveProvider] = useState("");

  const wsRef = useRef<WebSocket | null>(null);
  const micRef = useRef<LunaMicStreamer>(new LunaMicStreamer());
  const playerRef = useRef<LunaVoicePlayer>(new LunaVoicePlayer());
  const synthRef = useRef<LunaSpeechSynth>(new LunaSpeechSynth());
  const liveOnRef = useRef(false);
  const speakRepliesRef = useRef(true);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  liveOnRef.current = liveOn;
  speakRepliesRef.current = settings?.speakReplies ?? true;

  const sendWs = (payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  };

  const connectBridge = (info: HostBridgeInfo) => {
    if (!info.uiPort) return;
    wsRef.current?.close();
    const ws = new WebSocket(`ws://127.0.0.1:${info.uiPort}`);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      if (info.uiToken) ws.send(JSON.stringify({ token: info.uiToken }));
      setConnected(true);
    };
    ws.onclose = () => {
      setConnected(false);
      setTimeout(() => {
        window.luna.getBridgeInfo().then((latest) => {
          if (latest.brainReady) connectBridge(latest);
        });
      }, 800);
    };
    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        playerRef.current.playPcm16(ev.data);
        return;
      }
      const msg = JSON.parse(String(ev.data));
      switch (msg.type) {
        case "session.ready":
          setLabel(msg.label || "Listening");
          if (msg.mode) setMode(msg.mode);
          if (msg.speed) setSpeed(msg.speed);
          if (typeof msg.confirmations === "boolean") setFullIndependence(!msg.confirmations);
          if (msg.provider) setActiveProvider(msg.provider);
          setLiveOn(Boolean(msg.live));
          break;
        case "confirmations.updated":
          if (typeof msg.confirmations === "boolean") setFullIndependence(!msg.confirmations);
          break;
        case "label":
          setLabel(msg.label || "Listening");
          if (msg.label === "Listening") setPausedTask(null);
          break;
        case "say":
          setStatusMsg(msg.text || "");
          if (speakRepliesRef.current && !liveOnRef.current && msg.text) {
            synthRef.current.speak(String(msg.text));
          }
          break;
        case "error":
          setStatusMsg(msg.message || msg.code || "Error");
          setLabel("Error");
          break;
        case "live.state":
          setLiveOn(Boolean(msg.on));
          if (msg.error) setStatusMsg(msg.error);
          break;
        case "live.activity":
          if (msg.interrupted) playerRef.current.flush();
          break;
        case "live.transcript":
          if (msg.text) setStatusMsg(msg.text);
          break;
        case "task.updated": {
          const t = msg.task;
          if (t && t.state === "active" && typeof t.title === "string" && t.title.trim()) {
            setStatusMsg(`Working on: ${t.title.trim()}`);
          }
          break;
        }
        case "yield.paused":
          playerRef.current.flush();
          synthRef.current.stop();
          setLabel("Paused");
          setPausedTask(msg.task || "");
          setStatusMsg(`Paused: you moved the ${msg.reason}. You have control.`);
          break;
        case "stopped":
          playerRef.current.flush();
          synthRef.current.stop();
          setLabel("Listening");
          setPausedTask(null);
          setStatusMsg(msg.reason === "escape" ? "Stopped (Esc ×2)." : "Stopped.");
          window.luna.sendOverlayEvent({ type: "draw.clear" });
          break;
        case "cursor.move":
        case "cursor.click":
        case "cursor.withdraw":
        case "draw.command":
        case "draw.clear":
        case "confirm.request":
        case "ink.draw":
          window.luna.sendOverlayEvent(msg);
          break;
        default:
          break;
      }
    };
    wsRef.current = ws;
  };

  useEffect(() => {
    window.luna.getSettings().then((s) => {
      setSettings(s);
      setMode(s.mode);
      setSpeed(s.speed);
      setFullIndependence(Boolean(s.fullIndependence));
      if (!s.hasGeminiKey && !s.hasOpenAIKey && !s.hasOpenRouterKey) {
        setShowSettings(true);
        setStatusMsg("Demo mode active. Paste your GEMINI_API_KEY to unlock live control.");
      }
    });
    window.luna.getBridgeInfo().then((info) => {
      if (info.brainReady) connectBridge(info);
    });
    const offBridge = window.luna.onHostBridgeReady(connectBridge);
    const offShown = window.luna.onPillShown(() => {
      setTimeout(() => inputRef.current?.focus(), 40);
    });
    const offOverlay = window.luna.onOverlayEvent((msg) => {
      if (msg.type === "confirm.reply") {
        sendWs(msg);
      } else if (msg.type === "answer.copy" && typeof msg.text === "string") {
        window.luna.copyText(msg.text);
        setStatusMsg("Copied answer to clipboard.");
      }
    });
    const offTray = window.luna.onTrayAction((action, value) => {
      if (action === "settings") setShowSettings(true);
      else if (action === "clear-draw") sendWs({ type: "draw.clear" });
      else if (action === "mode" && value) changeMode(value as LunaMode);
      else if (action === "toggle-live") toggleLive();
    });
    return () => {
      offBridge();
      offShown();
      offOverlay();
      offTray();
      micRef.current.stop();
      synthRef.current.stop();
      wsRef.current?.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Auto-resize pill window height smoothly as drawers/status expand
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const obs = new ResizeObserver(() => {
      window.luna.resizePill(el.scrollHeight + 16);
    });
    obs.observe(el);
    window.luna.resizePill(el.scrollHeight + 16);
    return () => obs.disconnect();
  }, [showSettings, statusMsg, pausedTask]);

  const busy = label === "Thinking" || label === "Working";

  const submitInput = (e?: React.FormEvent) => {
    e?.preventDefault();
    const text = input.trim();
    if (!text) return;
    setInput("");
    setPausedTask(null);
    if (busy || liveOn) {
      sendWs({ type: "text.steer", text });
      setStatusMsg(`Steering: "${text}"`);
    } else {
      sendWs({ type: "text.send", text });
      setStatusMsg(`→ ${text}`);
    }
  };

  const changeMode = async (m: LunaMode) => {
    setMode(m);
    sendWs({ type: "mode.set", mode: m });
    await window.luna.saveSettings({ mode: m });
    setStatusMsg(`Mode: ${MODE_META[m].label} (${MODE_META[m].hint})`);
  };

  const changeSpeed = async (s: LunaSpeed) => {
    setSpeed(s);
    sendWs({ type: "speed.set", speed: s });
    await window.luna.saveSettings({ speed: s });
  };

  const toggleFullIndependence = async () => {
    const next = !fullIndependence;
    setFullIndependence(next);
    sendWs({ type: "confirmations.set", confirmations: !next });
    await window.luna.saveSettings({ fullIndependence: next });
    setStatusMsg(
      next
        ? "Auto mode on: actions run without confirmation prompts (Esc twice still stops everything)."
        : "Auto mode off: risky actions ask for confirmation first."
    );
  };

  const toggleMic = async () => {
    if (micOn) {
      micRef.current.stop();
      setMicOn(false);
      setMicLevel(0);
      if (!liveOn) sendWs({ type: "audio.end" });
      return;
    }
    synthRef.current.stop();
    playerRef.current.unlock();
    try {
      await micRef.current.start(
        (pcm) => {
          const ws = wsRef.current;
          if (ws && ws.readyState === WebSocket.OPEN) ws.send(pcm);
        },
        (lvl) => setMicLevel(lvl),
        liveOn
          ? undefined
          : () => {
              micRef.current.stop();
              setMicOn(false);
              setMicLevel(0);
              sendWs({ type: "audio.end" });
              setStatusMsg("Transcribing...");
            }
      );
      setMicOn(true);
      setStatusMsg(liveOn ? "Live mic streaming, talk anytime." : "Listening, speak and pause to send.");
    } catch (err) {
      setStatusMsg(`Mic error: ${String(err)}`);
    }
  };

  const toggleLive = async () => {
    if (liveOn) {
      sendWs({ type: "live.stop" });
      if (micOn) {
        micRef.current.stop();
        setMicOn(false);
        setMicLevel(0);
      }
      return;
    }
    synthRef.current.stop();
    playerRef.current.unlock();
    sendWs({
      type: "live.start",
      provider: settings?.liveProvider,
      speak: settings?.speakReplies ?? true,
    });
    if (!micOn) {
      try {
        await micRef.current.start(
          (pcm) => {
            const ws = wsRef.current;
            if (ws && ws.readyState === WebSocket.OPEN) ws.send(pcm);
          },
          (lvl) => setMicLevel(lvl)
        );
        setMicOn(true);
      } catch (err) {
        setStatusMsg(`Live mic error: ${String(err)}`);
      }
    }
  };

  const handleSaveSettings = async (patch: Partial<LunaSettings>, secrets?: SecretUpdate) => {
    const updated = await window.luna.saveSettings(patch, secrets);
    setSettings(updated);
    setStatusMsg("Restarting L.U.N.A. Brain...");
    const res = await window.luna.restartBrain();
    if (!res.ok) setStatusMsg(res.error || "Brain restart failed");
  };

  const orbState =
    label === "Paused"
      ? "paused"
      : label === "Error"
      ? "error"
      : liveOn
      ? "live"
      : micOn
      ? "listening"
      : label === "Working"
      ? "working"
      : label === "Thinking"
      ? "thinking"
      : "idle";

  return (
    <div className="p-2">
      <div ref={rootRef} className="luna-glass luna-drag rounded-2xl px-3 py-2.5 transition-all">
        {/* Main floating bar */}
        <div className="flex items-center gap-2.5">
          <LunaOrb state={orbState} level={micLevel} />

          <form onSubmit={submitInput} className="luna-no-drag flex-1 flex items-center gap-1.5">
            <input
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                busy || liveOn
                  ? "Steer L.U.N.A. mid-task (e.g. 'circle the EQ instead')..."
                  : mode === "guide"
                  ? "Ask L.U.N.A. to explain, circle or teach anything on screen..."
                  : "Tell L.U.N.A. what to click, drag, open or research..."
              }
              className="w-full bg-transparent text-[13px] text-white placeholder-slate-400/90 focus:outline-none"
            />
            {input.trim() && (
              <button
                type="submit"
                className="rounded-lg bg-indigo-500/80 p-1.5 text-white hover:bg-indigo-400 transition"
                title={busy ? "Steer mid-task" : "Send"}
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            )}
          </form>

          {/* Voice, Live, Stop, Settings */}
          <div className="luna-no-drag flex items-center gap-1">
            <button
              onClick={toggleMic}
              className={`rounded-lg p-1.5 transition ${
                micOn
                  ? "bg-sky-500/30 text-sky-200 ring-1 ring-sky-400/50"
                  : "text-slate-300 hover:bg-white/10"
              }`}
              title={micOn ? "Stop mic & send" : "Push-to-talk mic"}
            >
              {micOn ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            </button>

            <button
              onClick={toggleLive}
              className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                liveOn
                  ? "bg-teal-500/30 text-teal-200 ring-1 ring-teal-400/60"
                  : "text-slate-300 hover:bg-white/10"
              }`}
              title="Toggle always-on Skydive Live voice + video mode"
            >
              <Radio className="h-3.5 w-3.5" />
              <span>Live</span>
            </button>

            {busy && (
              <button
                onClick={() => sendWs({ type: "stop" })}
                className="inline-flex items-center gap-1 rounded-lg bg-rose-500/30 px-2 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/45 transition"
                title="Stop (or Esc twice)"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop
              </button>
            )}

            {pausedTask !== null && (
              <button
                onClick={() => sendWs({ type: "resume", text: pausedTask })}
                className="inline-flex items-center gap-1 rounded-lg bg-amber-500/30 px-2 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-500/45 transition"
                title="Resume paused task"
              >
                <Play className="h-3 w-3 fill-current" />
                Resume
              </button>
            )}

            <button
              onClick={() => sendWs({ type: "draw.clear" })}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-slate-200 transition"
              title="Clear screen annotations (Esc)"
            >
              <Eraser className="h-3.5 w-3.5" />
            </button>

            <button
              onClick={() => setShowSettings((v) => !v)}
              className={`rounded-lg p-1.5 transition ${
                showSettings ? "bg-indigo-500/30 text-indigo-200" : "text-slate-400 hover:bg-white/10 hover:text-slate-200"
              }`}
              title="Settings & API Keys"
            >
              <Settings className="h-3.5 w-3.5" />
            </button>

            <button
              onClick={() => window.luna.hidePill()}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-white/10 hover:text-slate-300 transition"
              title="Hide (Ctrl+Space to reopen)"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Mode, speed tier and status row */}
        <div className="luna-no-drag mt-2 flex items-center justify-between gap-2 text-[10px]">
          <div className="flex items-center gap-1">
            {(["guide", "drive", "background", "dry-run"] as LunaMode[]).map((m) => (
              <button
                key={m}
                onClick={() => changeMode(m)}
                title={MODE_META[m].hint}
                className={`rounded-md px-2 py-0.5 font-medium transition ${
                  mode === m
                    ? m === "drive"
                      ? "bg-cyan-500/30 text-cyan-200 ring-1 ring-cyan-400/40"
                      : "bg-indigo-500/30 text-indigo-200 ring-1 ring-indigo-400/40"
                    : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
                }`}
              >
                {MODE_META[m].label}
              </button>
            ))}

            <span className="mx-1 h-3 w-px bg-white/10" />

            {(["deliberate", "balanced", "fast"] as LunaSpeed[]).map((s) => (
              <button
                key={s}
                onClick={() => changeSpeed(s)}
                className={`rounded-md px-1.5 py-0.5 capitalize transition ${
                  speed === s ? "bg-white/15 text-white" : "text-slate-500 hover:text-slate-300"
                }`}
              >
                {s}
              </button>
            ))}

            <span className="mx-1 h-3 w-px bg-white/10" />

            <button
              onClick={toggleFullIndependence}
              title="Full independence: run actions without confirmation prompts (Esc twice still stops everything)"
              className={`rounded-md px-2 py-0.5 font-medium transition ${
                fullIndependence
                  ? "bg-amber-500/30 text-amber-200 ring-1 ring-amber-400/50"
                  : "text-slate-500 hover:bg-white/5 hover:text-slate-300"
              }`}
            >
              Auto
            </button>
          </div>

          <div className="flex items-center gap-1.5 text-slate-400">
            <span
              className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                connected ? "bg-emerald-400" : "bg-amber-400 animate-pulse"
              }`}
            />
            <span className="truncate max-w-[260px]">
              {`${label}${activeProvider ? ` · ${activeProvider}` : ""}`}
            </span>
          </div>
        </div>

        {/* Full-width wrapped status and error strip */}
        {statusMsg && (
          <div
            className={`luna-no-drag mt-2 flex items-start justify-between gap-2 rounded-lg px-2.5 py-1.5 text-[11px] leading-snug border ${
              label === "Error"
                ? "bg-rose-500/15 border-rose-400/35 text-rose-100"
                : label === "Paused"
                ? "bg-amber-500/15 border-amber-400/35 text-amber-100"
                : "bg-indigo-500/10 border-indigo-300/20 text-slate-200"
            }`}
          >
            <span className="break-words select-text flex-1">{statusMsg}</span>
            <button
              onClick={() => setStatusMsg("")}
              className="text-slate-400 hover:text-white shrink-0 mt-0.5"
              title="Dismiss message"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        )}

        {/* Settings and onboarding drawer */}
        {showSettings && settings && (
          <SettingsDrawer
            settings={settings}
            onSave={handleSaveSettings}
            onClose={() => setShowSettings(false)}
          />
        )}
      </div>
    </div>
  );
};
