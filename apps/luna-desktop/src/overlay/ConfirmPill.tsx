import React, { useEffect, useState } from "react";
import { ShieldAlert } from "lucide-react";
import type { ConfirmRequestPayload } from "../shared/types";

interface ConfirmPillProps {
  request: ConfirmRequestPayload | null;
  onReply: (confirmId: string, approved: boolean) => void;
  onHoverInteractive: (hovering: boolean) => void;
}

export const ConfirmPill: React.FC<ConfirmPillProps> = ({ request, onReply, onHoverInteractive }) => {
  const [remaining, setRemaining] = useState(60);

  useEffect(() => {
    if (!request) return;
    setRemaining(request.countdown_s || 60);
    const id = setInterval(() => {
      setRemaining((prev) => {
        if (prev <= 1) {
          clearInterval(id);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(id);
  }, [request]);

  if (!request) return null;

  const left = Math.min(Math.max(16, request.x - 160), window.innerWidth - 340);
  const top = Math.min(Math.max(88, request.y + 24), window.innerHeight - 130);

  return (
    <div
      className="animate-luna-in luna-glass pointer-events-auto fixed w-[320px] rounded-2xl p-3 border-amber-400/50"
      style={{ left, top }}
      onMouseEnter={() => onHoverInteractive(true)}
      onMouseLeave={() => onHoverInteractive(false)}
    >
      <div className="flex items-start gap-2">
        <ShieldAlert className="h-4 w-4 text-amber-300 shrink-0 mt-0.5" />
        <div className="flex-1 min-w-0">
          <div className="text-[11px] font-semibold text-amber-200">
            Confirm action ({remaining}s)
          </div>
          <p className="mt-0.5 text-xs text-slate-200 break-words">{request.summary}</p>
        </div>
      </div>
      <div className="mt-2.5 flex items-center justify-end gap-2">
        <button
          onClick={() => onReply(request.confirm_id, false)}
          className="rounded-lg bg-white/10 px-3 py-1 text-xs text-slate-200 hover:bg-white/20 transition"
        >
          Cancel
        </button>
        <button
          onClick={() => onReply(request.confirm_id, true)}
          className="rounded-lg bg-amber-500 px-3 py-1 text-xs font-semibold text-slate-950 hover:bg-amber-400 transition"
        >
          Now
        </button>
      </div>
    </div>
  );
};
