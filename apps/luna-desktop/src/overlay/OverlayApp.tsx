import React, { useEffect, useRef, useState } from "react";
import type { ConfirmRequestPayload, DrawCommand } from "../shared/types";
import { AgentCursor } from "./AgentCursor";
import { AnnotationCanvas, StoredDrawItem } from "./AnnotationCanvas";
import { ConfirmPill } from "./ConfirmPill";

const GUIDE_FADE_MS = 14000;
const ANSWER_FADE_MS = 45000;

export const OverlayApp: React.FC = () => {
  const [cursorTarget, setCursorTarget] = useState<{ x: number; y: number; label: string; state: string } | null>(null);
  const [ripple, setRipple] = useState<{ x: number; y: number; id: number } | null>(null);
  const [draws, setDraws] = useState<StoredDrawItem[]>([]);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequestPayload | null>(null);
  const hoverCountRef = useRef(0);
  const cursorTimerRef = useRef<number | null>(null);

  const handleHoverInteractive = (hovering: boolean) => {
    hoverCountRef.current = Math.max(0, hoverCountRef.current + (hovering ? 1 : -1));
    window.luna.setOverlayIgnoreMouse(hoverCountRef.current === 0);
  };

  useEffect(() => {
    const off = window.luna.onOverlayEvent((msg) => {
      const type = String(msg.type || "");
      if (type === "cursor.move") {
        setCursorTarget({
          x: Number(msg.x || 0),
          y: Number(msg.y || 0),
          label: String(msg.label || ""),
          state: String(msg.state || "working"),
        });
        if (cursorTimerRef.current) window.clearTimeout(cursorTimerRef.current);
        cursorTimerRef.current = window.setTimeout(() => setCursorTarget(null), 6000);
      } else if (type === "cursor.click") {
        setRipple({ x: Number(msg.x || 0), y: Number(msg.y || 0), id: Date.now() });
        window.setTimeout(() => setRipple(null), 600);
      } else if (type === "cursor.withdraw") {
        setCursorTarget(null);
      } else if (type === "draw.clear") {
        setDraws([]);
        hoverCountRef.current = 0;
        window.luna.setOverlayIgnoreMouse(true);
      } else if (type === "draw.command") {
        const data = msg.data as DrawCommand;
        if (!data) return;
        if (data.shape === "erase" && data.eraseId) {
          setDraws((prev) => prev.filter((it) => it.id !== data.eraseId));
          return;
        }
        const key = data.id || `d_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
        const item: StoredDrawItem = { ...data, key, createdAt: Date.now() };
        setDraws((prev) => {
          const without = data.id ? prev.filter((it) => it.id !== data.id) : prev;
          return [...without.slice(-23), item];
        });
        if (!data.keep) {
          const ttl = data.shape === "answer" ? ANSWER_FADE_MS : GUIDE_FADE_MS;
          window.setTimeout(() => {
            setDraws((prev) => prev.filter((it) => it.key !== key));
          }, ttl);
        }
      } else if (type === "confirm.request") {
        setConfirmReq(msg as unknown as ConfirmRequestPayload);
      }
    });
    return () => {
      off();
      if (cursorTimerRef.current) window.clearTimeout(cursorTimerRef.current);
    };
  }, []);

  const handleConfirmReply = (confirmId: string, approved: boolean) => {
    setConfirmReq(null);
    hoverCountRef.current = 0;
    window.luna.setOverlayIgnoreMouse(true);
    window.luna.sendOverlayEvent({ type: "confirm.reply", confirm_id: confirmId, approved });
  };

  const handleDismiss = (key: string) => {
    setDraws((prev) => prev.filter((it) => it.key !== key));
    hoverCountRef.current = 0;
    window.luna.setOverlayIgnoreMouse(true);
  };

  return (
    <div className="fixed inset-0 bg-transparent overflow-hidden">
      <AnnotationCanvas
        items={draws}
        onDismiss={handleDismiss}
        onCopyAnswer={(text) => window.luna.sendOverlayEvent({ type: "answer.copy", text })}
        onHoverInteractive={handleHoverInteractive}
      />
      <AgentCursor target={cursorTarget} ripple={ripple} />
      <ConfirmPill
        request={confirmReq}
        onReply={handleConfirmReply}
        onHoverInteractive={handleHoverInteractive}
      />
    </div>
  );
};
