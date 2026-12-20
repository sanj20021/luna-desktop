import React from "react";

interface LunaOrbProps {
  state: "idle" | "listening" | "thinking" | "working" | "live" | "paused" | "error";
  level?: number;
}

export const LunaOrb: React.FC<LunaOrbProps> = ({ state, level = 0 }) => {
  const palette: Record<LunaOrbProps["state"], { ring: string; core: string; glow: string }> = {
    idle: {
      ring: "border-indigo-300/40",
      core: "from-indigo-400 to-violet-500",
      glow: "rgba(129, 140, 248, 0.35)",
    },
    listening: {
      ring: "border-sky-300/80",
      core: "from-sky-300 to-indigo-500",
      glow: "rgba(56, 189, 248, 0.55)",
    },
    thinking: {
      ring: "border-violet-300/80 border-t-transparent",
      core: "from-violet-300 to-fuchsia-500",
      glow: "rgba(167, 139, 250, 0.55)",
    },
    working: {
      ring: "border-cyan-300/80 border-b-transparent",
      core: "from-cyan-300 to-indigo-500",
      glow: "rgba(34, 211, 238, 0.55)",
    },
    live: {
      ring: "border-teal-300/90",
      core: "from-teal-300 to-cyan-500",
      glow: "rgba(45, 212, 191, 0.65)",
    },
    paused: {
      ring: "border-amber-300/90",
      core: "from-amber-300 to-orange-500",
      glow: "rgba(251, 191, 36, 0.55)",
    },
    error: {
      ring: "border-rose-400/90",
      core: "from-rose-400 to-red-600",
      glow: "rgba(251, 113, 133, 0.55)",
    },
  };

  const p = palette[state];
  const scale = state === "listening" || state === "live" ? 1 + level * 0.22 : 1;

  return (
    <div className="relative flex h-9 w-9 shrink-0 items-center justify-center">
      {(state === "listening" || state === "live") && (
        <span
          className={`animate-luna-pulse absolute inset-0 rounded-full border ${p.ring}`}
        />
      )}
      <span
        className={`absolute inset-0 rounded-full border-2 ${p.ring} ${
          state === "thinking" || state === "working" ? "animate-luna-spin" : ""
        }`}
      />
      <div
        className={`relative flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br ${p.core} transition-transform duration-75`}
        style={{
          transform: `scale(${scale})`,
          boxShadow: `0 0 14px ${p.glow}`,
        }}
      >
        <svg viewBox="0 0 24 24" className="h-3.5 w-3.5 text-slate-950" fill="currentColor">
          <path d="M19.5 14.2A7.5 7.5 0 0 1 9.8 4.5a7.5 7.5 0 1 0 9.7 9.7Z" />
        </svg>
      </div>
    </div>
  );
};
