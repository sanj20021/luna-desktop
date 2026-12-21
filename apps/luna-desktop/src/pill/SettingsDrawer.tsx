import React, { useState } from "react";
import { Check, ExternalLink, KeyRound, RefreshCw, ShieldCheck } from "lucide-react";
import type { LunaSettings, SecretUpdate } from "../shared/types";

interface SettingsDrawerProps {
  settings: LunaSettings;
  onSave: (patch: Partial<LunaSettings>, secrets?: SecretUpdate) => Promise<void>;
  onClose: () => void;
}

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({ settings, onSave, onClose }) => {
  const [geminiKey, setGeminiKey] = useState("");
  const [openaiKey, setOpenaiKey] = useState("");
  const [openrouterKey, setOpenrouterKey] = useState("");
  const [provider, setProvider] = useState(settings.provider);
  const [liveProvider, setLiveProvider] = useState(settings.liveProvider);
  const [decider, setDecider] = useState(settings.decider);
  const [stt, setStt] = useState(settings.stt);
  const [speakReplies, setSpeakReplies] = useState(settings.speakReplies);
  const [driveConsent, setDriveConsent] = useState(settings.driveConsent);
  const [fullIndependence, setFullIndependence] = useState(settings.fullIndependence);
  const [saving, setSaving] = useState(false);

  const applyPreset = (tier: "studio" | "balanced" | "lite" | "local") => {
    if (tier === "studio") {
      setProvider("gemini:gemini-4-hydrogen");
      setLiveProvider("gemini-live:gemini-3.8-live");
    } else if (tier === "balanced") {
      setProvider("gemini:gemini-3.8-flash");
      setLiveProvider("gemini-live:gemini-3.8-live");
    } else if (tier === "local") {
      setProvider("ollama:qwen3-vl:8b-luna");
      setLiveProvider("gemini-live:gemini-3.8-live");
    } else {
      setProvider("gemini:gemini-3.5-flash-lite");
      setLiveProvider("gemini-live:gemini-3.8-live");
    }
    setDecider("local");
    setStt("gemini:gemini-3.5-flash-lite");
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const secrets: SecretUpdate = {};
      if (geminiKey.trim()) secrets.geminiKey = geminiKey.trim();
      if (openaiKey.trim()) secrets.openaiKey = openaiKey.trim();
      if (openrouterKey.trim()) secrets.openrouterKey = openrouterKey.trim();
      await onSave(
        {
          provider,
          liveProvider,
          decider,
          stt,
          speakReplies,
          driveConsent,
          fullIndependence,
        },
        Object.keys(secrets).length ? secrets : undefined
      );
      setGeminiKey("");
      setOpenaiKey("");
      setOpenrouterKey("");
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="luna-no-drag mt-2 border-t border-indigo-200/15 pt-3 text-xs text-slate-200 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 font-semibold text-indigo-200">
          <KeyRound className="h-3.5 w-3.5" />
          <span>L.U.N.A. settings and DPAPI vault</span>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => applyPreset("studio")}
            title="Free tier: 5 RPM / 20 RPD (gemini-4-hydrogen; gemini-4-neon requires billing linked)"
            className="rounded-md bg-violet-500/25 px-2 py-1 text-[10px] font-medium text-violet-200 hover:bg-violet-500/40 transition"
          >
            Studio (smart)
          </button>
          <button
            onClick={() => applyPreset("balanced")}
            title="Free tier: 5 RPM / 20 RPD (gemini-3.8-flash)"
            className="rounded-md bg-indigo-500/25 px-2 py-1 text-[10px] font-medium text-indigo-200 hover:bg-indigo-500/40 transition"
          >
            Balanced
          </button>
          <button
            onClick={() => applyPreset("lite")}
            title="Free tier: 15 RPM / 500 RPD (gemini-3.5-flash-lite)"
            className="rounded-md bg-white/10 px-2 py-1 text-[10px] font-medium text-slate-200 hover:bg-white/20 transition"
          >
            Fast (500/day)
          </button>
          <button
            onClick={() => applyPreset("local")}
            title="Runs locally on your RTX 4070 via Ollama (zero quota, unlimited clicks)"
            className="rounded-md bg-emerald-500/25 px-2 py-1 text-[10px] font-medium text-emerald-200 hover:bg-emerald-500/40 transition"
          >
            Local (4070)
          </button>
        </div>
      </div>

      {/* API Keys */}
      <div className="space-y-2 rounded-lg bg-slate-950/45 p-2.5 border border-white/5">
        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="text-[11px] text-slate-300">
              GEMINI_API_KEY{" "}
              {settings.hasGeminiKey && (
                <span className="ml-1 inline-flex items-center gap-0.5 text-emerald-300">
                  <Check className="h-3 w-3" /> Saved
                </span>
              )}
            </label>
            <button
              onClick={() => window.luna.openExternal("https://aistudio.google.com/apikey")}
              className="inline-flex items-center gap-1 text-[10px] text-indigo-300 hover:underline"
            >
              Get key / claim AI Pro credits <ExternalLink className="h-2.5 w-2.5" />
            </button>
          </div>
          <input
            type="password"
            value={geminiKey}
            onChange={(e) => setGeminiKey(e.target.value)}
            placeholder={settings.hasGeminiKey ? "•••••••• (leave blank to keep)" : "Paste AIza..."}
            className="w-full rounded-md bg-slate-900/90 border border-indigo-200/20 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-indigo-400 focus:outline-none"
          />
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[10px] text-slate-400 block mb-0.5">
              OpenAI key {settings.hasOpenAIKey ? "(saved)" : "(optional)"}
            </label>
            <input
              type="password"
              value={openaiKey}
              onChange={(e) => setOpenaiKey(e.target.value)}
              placeholder={settings.hasOpenAIKey ? "••••" : "sk-..."}
              className="w-full rounded-md bg-slate-900/90 border border-white/10 px-2 py-1 text-[11px] text-white placeholder-slate-500 focus:border-indigo-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="text-[10px] text-slate-400 block mb-0.5">
              OpenRouter key {settings.hasOpenRouterKey ? "(saved)" : "(optional)"}
            </label>
            <input
              type="password"
              value={openrouterKey}
              onChange={(e) => setOpenrouterKey(e.target.value)}
              placeholder={settings.hasOpenRouterKey ? "••••" : "sk-or-..."}
              className="w-full rounded-md bg-slate-900/90 border border-white/10 px-2 py-1 text-[11px] text-white placeholder-slate-500 focus:border-indigo-400 focus:outline-none"
            />
          </div>
        </div>
        <p className="flex items-center gap-1 text-[10px] text-slate-400">
          <ShieldCheck className="h-3 w-3 text-emerald-400 shrink-0" />
          Encrypted with Windows DPAPI (<code>safeStorage</code>); never written in plaintext or sent anywhere else.
        </p>
      </div>

      {/* Model selectors */}
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="text-[10px] text-slate-400 block mb-0.5">Planner model</label>
          <input
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            className="w-full rounded-md bg-slate-900/80 border border-white/10 px-2 py-1 text-[11px] text-white"
          />
        </div>
        <div>
          <label className="text-[10px] text-slate-400 block mb-0.5">Live voice model</label>
          <input
            value={liveProvider}
            onChange={(e) => setLiveProvider(e.target.value)}
            className="w-full rounded-md bg-slate-900/80 border border-white/10 px-2 py-1 text-[11px] text-white"
          />
        </div>
        <div>
          <label className="text-[10px] text-slate-400 block mb-0.5">Safety decider</label>
          <input
            value={decider}
            onChange={(e) => setDecider(e.target.value)}
            className="w-full rounded-md bg-slate-900/80 border border-white/10 px-2 py-1 text-[11px] text-white"
          />
        </div>
        <div>
          <label className="text-[10px] text-slate-400 block mb-0.5">Speech-to-text</label>
          <input
            value={stt}
            onChange={(e) => setStt(e.target.value)}
            className="w-full rounded-md bg-slate-900/80 border border-white/10 px-2 py-1 text-[11px] text-white"
          />
        </div>
      </div>

      {/* Toggles */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px]">
        <label className="flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={driveConsent}
            onChange={(e) => setDriveConsent(e.target.checked)}
            className="accent-indigo-400"
          />
          Allow Drive mode (mouse and keyboard)
        </label>
        <label className="flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={speakReplies}
            onChange={(e) => setSpeakReplies(e.target.checked)}
            className="accent-indigo-400"
          />
          Speak replies in Live mode
        </label>
        <label className="flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={fullIndependence}
            onChange={(e) => setFullIndependence(e.target.checked)}
            className="accent-amber-400"
          />
          Full independence (skip confirmation prompts)
        </label>
      </div>

      {/* Footer actions */}
      <div className="flex items-center justify-between pt-1">
        <button
          onClick={() => window.luna.quit()}
          className="text-[11px] text-rose-300/80 hover:text-rose-200 transition"
        >
          Quit L.U.N.A.
        </button>
        <div className="flex items-center gap-2">
          <button
            onClick={onClose}
            className="rounded-md bg-white/5 px-3 py-1 text-[11px] text-slate-300 hover:bg-white/10 transition"
          >
            Cancel
          </button>
          <button
            disabled={saving}
            onClick={handleSave}
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-500 px-3 py-1 text-[11px] font-medium text-white hover:bg-indigo-400 disabled:opacity-50 transition"
          >
            {saving && <RefreshCw className="h-3 w-3 animate-spin" />}
            Save and restart brain
          </button>
        </div>
      </div>
    </div>
  );
};
