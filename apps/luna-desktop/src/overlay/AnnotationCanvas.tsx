import React, { useState } from "react";
import { marked } from "marked";
import { Copy, X } from "lucide-react";
import type { DrawCommand } from "../shared/types";

export interface StoredDrawItem extends DrawCommand {
  key: string;
  createdAt: number;
}

const NAMED_COLORS: Record<string, string> = {
  red: "#f87171",
  orange: "#fb923c",
  yellow: "#facc15",
  green: "#4ade80",
  mint: "#6ee7b7",
  teal: "#2dd4bf",
  cyan: "#22d3ee",
  blue: "#60a5fa",
  indigo: "#818cf8",
  purple: "#c084fc",
  pink: "#f472b6",
  brown: "#d6a27e",
  gray: "#cbd5e1",
  white: "#f8fafc",
  black: "#0f172a",
};

function resolveColor(c?: string, fallback = "#38bdf8"): string {
  if (!c) return fallback;
  return NAMED_COLORS[c.toLowerCase()] || c;
}

function escapeHtml(raw: string): string {
  return raw
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderSafeMarkdown(text: string): string {
  // Escape raw HTML tags first so untrusted screen text can never inject scripts/HTML
  const escaped = escapeHtml(text);
  return marked.parse(escaped, { async: false, breaks: true }) as string;
}

interface AnnotationCanvasProps {
  items: StoredDrawItem[];
  onDismiss: (key: string) => void;
  onCopyAnswer: (text: string) => void;
  onHoverInteractive: (hovering: boolean) => void;
}

export const AnnotationCanvas: React.FC<AnnotationCanvasProps> = ({
  items,
  onDismiss,
  onCopyAnswer,
  onHoverInteractive,
}) => {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const svgItems = items.filter(
    (it) =>
      it.shape === "box" ||
      it.shape === "highlight" ||
      it.shape === "circle" ||
      it.shape === "ellipse" ||
      it.shape === "line" ||
      it.shape === "arrow" ||
      it.shape === "stroke" ||
      it.shape === "pen" ||
      it.shape === "marker"
  );

  const htmlItems = items.filter(
    (it) => it.shape === "step" || it.shape === "label" || it.shape === "card" || it.shape === "text" || it.shape === "answer"
  );

  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden">
      {/* Vector shapes layer */}
      <svg className="fixed inset-0 h-full w-full">
        <defs>
          <filter id="luna-glow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="3.5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {svgItems.map((it) => {
          const color = resolveColor(it.color, it.shape === "marker" ? "#facc15" : "#38bdf8");
          const strokeW = it.width || (it.shape === "marker" ? 14 : 3);

          if (it.shape === "box" || it.shape === "highlight") {
            const x = it.x ?? 0;
            const y = it.y ?? 0;
            const w = it.w ?? 0;
            const h = it.h ?? 0;
            return (
              <g key={it.key} filter="url(#luna-glow)">
                <rect
                  x={x}
                  y={y}
                  width={w}
                  height={h}
                  rx={8}
                  fill={`${color}18`}
                  stroke={color}
                  strokeWidth={strokeW}
                />
                {it.label && (
                  <g>
                    <rect x={x} y={Math.max(4, y - 24)} width={Math.max(60, it.label.length * 7.2 + 16)} height={20} rx={10} fill="#0f172aee" stroke={color} strokeWidth={1.2} />
                    <text x={x + 9} y={Math.max(18, y - 10)} fill="#f8fafc" fontSize={11} fontWeight={600}>
                      {it.label}
                    </text>
                  </g>
                )}
              </g>
            );
          }

          if (it.shape === "circle") {
            const x = it.x ?? 0;
            const y = it.y ?? 0;
            const r = it.r ?? 24;
            return (
              <g key={it.key} filter="url(#luna-glow)">
                <circle cx={x} cy={y} r={r} fill={`${color}14`} stroke={color} strokeWidth={strokeW} />
                {it.label && (
                  <g>
                    <rect
                      x={x - Math.max(40, it.label.length * 3.6 + 8)}
                      y={Math.max(4, y - r - 26)}
                      width={Math.max(80, it.label.length * 7.2 + 16)}
                      height={20}
                      rx={10}
                      fill="#0f172aee"
                      stroke={color}
                      strokeWidth={1.2}
                    />
                    <text x={x} y={Math.max(18, y - r - 12)} fill="#f8fafc" fontSize={11} fontWeight={600} textAnchor="middle">
                      {it.label}
                    </text>
                  </g>
                )}
              </g>
            );
          }

          if (it.shape === "ellipse") {
            const x = it.x ?? 0;
            const y = it.y ?? 0;
            const w = it.w ?? 40;
            const h = it.h ?? 30;
            return (
              <ellipse
                key={it.key}
                cx={x + w / 2}
                cy={y + h / 2}
                rx={w / 2}
                ry={h / 2}
                fill={`${color}14`}
                stroke={color}
                strokeWidth={strokeW}
                filter="url(#luna-glow)"
              />
            );
          }

          if (it.shape === "line" || it.shape === "arrow") {
            const x1 = it.x1 ?? 0;
            const y1 = it.y1 ?? 0;
            const x2 = it.x2 ?? 0;
            const y2 = it.y2 ?? 0;
            const dx = x2 - x1;
            const dy = y2 - y1;
            const len = Math.hypot(dx, dy) || 1;
            const mx = (x1 + x2) / 2 - (it.straight ? 0 : (dy / len) * Math.min(36, len * 0.16));
            const my = (y1 + y2) / 2 + (it.straight ? 0 : (dx / len) * Math.min(36, len * 0.16));
            const angle = Math.atan2(y2 - my, x2 - mx);
            const headLen = 13;
            const p1x = x2 - headLen * Math.cos(angle - Math.PI / 6);
            const p1y = y2 - headLen * Math.sin(angle - Math.PI / 6);
            const p2x = x2 - headLen * Math.cos(angle + Math.PI / 6);
            const p2y = y2 - headLen * Math.sin(angle + Math.PI / 6);
            const pathD = it.shape === "line" || it.straight ? `M ${x1} ${y1} L ${x2} ${y2}` : `M ${x1} ${y1} Q ${mx} ${my} ${x2} ${y2}`;
            return (
              <g key={it.key} filter="url(#luna-glow)">
                <path d={pathD} fill="none" stroke={color} strokeWidth={strokeW} strokeLinecap="round" />
                {it.shape === "arrow" && (
                  <polygon points={`${x2},${y2} ${p1x},${p1y} ${p2x},${p2y}`} fill={color} />
                )}
                {it.label && (
                  <text x={mx} y={my - 8} fill="#f8fafc" fontSize={12} fontWeight={600} textAnchor="middle" paintOrder="stroke" stroke="#0f172a" strokeWidth={4}>
                    {it.label}
                  </text>
                )}
              </g>
            );
          }

          if (it.shape === "stroke" && it.pts && it.pts.length >= 2) {
            const d = it.pts.map((p, idx) => `${idx === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");
            return <path key={it.key} d={d} fill="none" stroke={color} strokeWidth={strokeW} strokeLinecap="round" strokeLinejoin="round" filter="url(#luna-glow)" />;
          }

          if ((it.shape === "pen" || it.shape === "marker") && it.moves && it.moves.length > 0) {
            let cx = it.x ?? 0;
            let cy = it.y ?? 0;
            const segs = [`M ${cx} ${cy}`];
            for (const mv of it.moves) {
              cx += mv.dx;
              cy += mv.dy;
              segs.push(`L ${cx} ${cy}`);
            }
            return (
              <path
                key={it.key}
                d={segs.join(" ")}
                fill="none"
                stroke={color}
                strokeOpacity={it.shape === "marker" ? 0.45 : 0.95}
                strokeWidth={strokeW}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            );
          }

          return null;
        })}
      </svg>

      {/* HTML annotations layer (badges, cards, Markdown answers) */}
      {htmlItems.map((it) => {
        const color = resolveColor(it.color, "#818cf8");

        if (it.shape === "step") {
          return (
            <div
              key={it.key}
              className="animate-luna-in absolute flex items-center gap-1.5"
              style={{ left: (it.x ?? 0) - 14, top: (it.y ?? 0) - 14 }}
            >
              <div
                className="flex h-7 w-7 items-center justify-center rounded-full text-xs font-bold text-slate-950 shadow-lg"
                style={{ background: color, boxShadow: `0 0 16px ${color}` }}
              >
                {it.n ?? 1}
              </div>
              {it.label && (
                <div className="luna-glass rounded-full px-2.5 py-0.5 text-[11px] font-medium text-white whitespace-nowrap">
                  {it.label}
                </div>
              )}
            </div>
          );
        }

        if (it.shape === "label" || it.shape === "text") {
          return (
            <div
              key={it.key}
              className="animate-luna-in luna-glass absolute rounded-full px-2.5 py-1 text-xs font-semibold text-white whitespace-nowrap"
              style={{ left: it.x ?? 0, top: it.y ?? 0, borderColor: `${color}88` }}
            >
              {it.text || it.label}
            </div>
          );
        }

        if (it.shape === "card") {
          return (
            <div
              key={it.key}
              className="animate-luna-in luna-glass pointer-events-auto absolute max-w-xs rounded-xl px-3.5 py-2.5 text-xs text-slate-100"
              style={{ left: it.x ?? 24, top: it.y ?? 100 }}
              onMouseEnter={() => onHoverInteractive(true)}
              onMouseLeave={() => onHoverInteractive(false)}
            >
              <div className="flex items-start justify-between gap-2">
                <p className="whitespace-pre-wrap leading-relaxed">{it.text}</p>
                <button
                  onClick={() => onDismiss(it.key)}
                  className="text-slate-400 hover:text-white shrink-0"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          );
        }

        if (it.shape === "answer") {
          const text = it.text || "";
          const posStyle =
            it.x !== undefined && it.y !== undefined
              ? { left: Math.min(window.innerWidth - 420, Math.max(20, it.x)), top: Math.min(window.innerHeight - 260, Math.max(100, it.y)) }
              : { right: 24, bottom: 28 };
          return (
            <div
              key={it.key}
              className="animate-luna-in luna-glass pointer-events-auto fixed w-[390px] max-h-[60vh] overflow-y-auto rounded-2xl p-4 text-[13px]"
              style={posStyle}
              onMouseEnter={() => onHoverInteractive(true)}
              onMouseLeave={() => onHoverInteractive(false)}
            >
              <div className="mb-2 flex items-center justify-between border-b border-indigo-200/15 pb-1.5">
                <span className="text-[11px] font-semibold tracking-wide text-indigo-300 uppercase">
                  L.U.N.A. Answer
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => {
                      onCopyAnswer(text);
                      setCopiedKey(it.key);
                      setTimeout(() => setCopiedKey(null), 1500);
                    }}
                    className="inline-flex items-center gap-1 rounded-md bg-white/10 px-2 py-0.5 text-[10px] text-slate-200 hover:bg-white/20"
                  >
                    <Copy className="h-3 w-3" />
                    {copiedKey === it.key ? "Copied" : "Copy"}
                  </button>
                  <button
                    onClick={() => onDismiss(it.key)}
                    className="rounded-md p-0.5 text-slate-400 hover:bg-white/10 hover:text-white"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
              <div
                className="luna-answer-md"
                dangerouslySetInnerHTML={{ __html: renderSafeMarkdown(text) }}
              />
            </div>
          );
        }

        return null;
      })}
    </div>
  );
};
