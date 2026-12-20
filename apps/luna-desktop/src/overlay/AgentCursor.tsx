import React, { useEffect, useRef, useState } from "react";

interface AgentCursorProps {
  target: { x: number; y: number; label: string; state: string } | null;
  ripple: { x: number; y: number; id: number } | null;
}

export const AgentCursor: React.FC<AgentCursorProps> = ({ target, ripple }) => {
  const [pos, setPos] = useState<{ x: number; y: number }>({ x: -100, y: -100 });
  const [visible, setVisible] = useState(false);
  const posRef = useRef({ x: 640, y: 360 });
  const velRef = useRef({ x: 0, y: 0 });
  const targetRef = useRef(target);

  targetRef.current = target;

  useEffect(() => {
    if (!target) {
      setVisible(false);
      return;
    }
    setVisible(true);
    let raf = 0;
    const step = () => {
      const t = targetRef.current;
      if (!t) return;
      // Smooth spring interpolation at 60-120 Hz
      const k = 0.22;
      const damp = 0.72;
      const ax = (t.x - posRef.current.x) * k;
      const ay = (t.y - posRef.current.y) * k;
      velRef.current.x = (velRef.current.x + ax) * damp;
      velRef.current.y = (velRef.current.y + ay) * damp;
      posRef.current.x += velRef.current.x;
      posRef.current.y += velRef.current.y;
      setPos({ x: posRef.current.x, y: posRef.current.y });
      if (
        Math.hypot(t.x - posRef.current.x, t.y - posRef.current.y) > 0.4 ||
        Math.hypot(velRef.current.x, velRef.current.y) > 0.2
      ) {
        raf = requestAnimationFrame(step);
      }
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target]);

  const color =
    target?.state === "thinking"
      ? "#a78bfa"
      : target?.state === "pointing"
      ? "#38bdf8"
      : target?.state === "dry-run"
      ? "#fbbf24"
      : "#22d3ee";

  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden">
      {ripple && (
        <div
          key={ripple.id}
          className="animate-luna-ripple absolute rounded-full border-2"
          style={{
            left: ripple.x,
            top: ripple.y,
            width: 34,
            height: 34,
            borderColor: color,
            boxShadow: `0 0 18px ${color}`,
          }}
        />
      )}

      {visible && target && (
        <div
          className="absolute will-change-transform"
          style={{
            left: 0,
            top: 0,
            transform: `translate(${pos.x}px, ${pos.y}px)`,
          }}
        >
          {/* Glowing Lunar Pointer SVG */}
          <svg
            width="28"
            height="28"
            viewBox="0 0 28 28"
            className="drop-shadow-[0_0_10px_rgba(34,211,238,0.65)]"
            style={{ transform: "translate(-2px, -2px)" }}
          >
            <path
              d="M4 3 L23 12.5 L14.5 14.8 L11.5 23.5 Z"
              fill={color}
              stroke="#0f172a"
              strokeWidth="1.8"
              strokeLinejoin="round"
            />
          </svg>
          {target.label && (
            <div
              className="luna-glass absolute left-6 top-4 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11px] font-medium text-white"
              style={{ borderColor: `${color}88` }}
            >
              {target.label}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
