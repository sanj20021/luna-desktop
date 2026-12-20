export type LunaMode = "guide" | "drive" | "background" | "dry-run";
export type LunaSpeed = "deliberate" | "balanced" | "fast";

export interface LunaSettings {
  mode: LunaMode;
  speed: LunaSpeed;
  provider: string;
  liveProvider: string;
  decider: string;
  stt: string;
  speakReplies: boolean;
  driveConsent: boolean;
  fullIndependence: boolean;
  hotkey: string;
  hasGeminiKey: boolean;
  hasOpenAIKey: boolean;
  hasOpenRouterKey: boolean;
}

export interface SecretUpdate {
  geminiKey?: string;
  openaiKey?: string;
  openrouterKey?: string;
}

export interface HostBridgeInfo {
  uiPort: number;
  uiToken: string;
  brainUrl: string;
  brainReady: boolean;
}

export interface DrawCommand {
  shape:
    | "box"
    | "highlight"
    | "circle"
    | "ellipse"
    | "line"
    | "arrow"
    | "stroke"
    | "step"
    | "label"
    | "card"
    | "text"
    | "pen"
    | "marker"
    | "erase"
    | "answer";
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  r?: number;
  x1?: number;
  y1?: number;
  x2?: number;
  y2?: number;
  pts?: Array<{ x: number; y: number }>;
  moves?: Array<{ dx: number; dy: number }>;
  n?: number;
  label?: string;
  text?: string;
  id?: string;
  eraseId?: string;
  color?: string;
  keep?: boolean;
  width?: number;
  speed?: number | string;
  straight?: boolean;
}

export interface ConfirmRequestPayload {
  confirm_id: string;
  summary: string;
  countdown_s: number;
  x: number;
  y: number;
}

export interface LunaAPI {
  getSettings: () => Promise<LunaSettings>;
  saveSettings: (patch: Partial<LunaSettings>, secrets?: SecretUpdate) => Promise<LunaSettings>;
  getBridgeInfo: () => Promise<HostBridgeInfo>;
  restartBrain: () => Promise<{ ok: boolean; error?: string }>;
  resizePill: (height: number) => void;
  hidePill: () => void;
  setOverlayIgnoreMouse: (ignore: boolean) => void;
  sendOverlayEvent: (msg: Record<string, unknown>) => void;
  onOverlayEvent: (cb: (msg: Record<string, unknown>) => void) => () => void;
  onHostBridgeReady: (cb: (info: HostBridgeInfo) => void) => () => void;
  onPillShown: (cb: () => void) => () => void;
  onTrayAction: (cb: (action: string, value?: string) => void) => () => void;
  openExternal: (url: string) => void;
  copyText: (text: string) => void;
  quit: () => void;
}

declare global {
  interface Window {
    luna: LunaAPI;
  }
}
