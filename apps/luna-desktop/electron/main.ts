import {
  app,
  BrowserWindow,
  clipboard,
  globalShortcut,
  ipcMain,
  Menu,
  nativeImage,
  safeStorage,
  screen,
  shell,
  Tray,
} from "electron";
import { ChildProcess, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const PREFERRED_BRAIN_PORT = 8765;
const PREFERRED_UI_PORT = 8766;
let activeBrainPort = PREFERRED_BRAIN_PORT;
let activeUiPort = PREFERRED_UI_PORT;
const LUNA_DIR = path.join(os.homedir(), ".luna");
const SETTINGS_PATH = path.join(LUNA_DIR, "settings.json");
const SECRETS_PATH = path.join(LUNA_DIR, "secrets.enc");
const LOG_PATH = path.join(LUNA_DIR, "luna.log");

function appendLog(tag: string, message: string): void {
  try {
    ensureLunaDir();
    const line = `[${new Date().toISOString()}] [${tag}] ${message}\n`;
    fs.appendFileSync(LOG_PATH, line, "utf-8");
  } catch {
    // ignore logging failure
  }
}

// Resolve repo root (apps/luna-desktop/dist-electron -> ../../..)
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const VENV_PYTHON = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");

interface StoredSettings {
  mode: "guide" | "drive" | "background" | "dry-run";
  speed: "deliberate" | "balanced" | "fast";
  provider: string;
  liveProvider: string;
  decider: string;
  stt: string;
  speakReplies: boolean;
  driveConsent: boolean;
  fullIndependence: boolean;
  hotkey: string;
}

const DEFAULT_SETTINGS: StoredSettings = {
  mode: "guide",
  speed: "balanced",
  provider: "gemini:gemini-3.5-flash-lite",
  liveProvider: "gemini-live:gemini-3.8-live",
  decider: "local",
  stt: "gemini:gemini-3.5-flash-lite",
  speakReplies: true,
  driveConsent: true,
  fullIndependence: false,
  hotkey: "Control+Space",
};

interface SecretsMap {
  GEMINI_API_KEY?: string;
  OPENAI_API_KEY?: string;
  OPENROUTER_API_KEY?: string;
}

let pillWindow: BrowserWindow | null = null;
let overlayWindow: BrowserWindow | null = null;
let tray: Tray | null = null;
let brainProc: ChildProcess | null = null;
let hostProc: ChildProcess | null = null;
let ownerToken = crypto.randomBytes(32).toString("hex");
let uiToken = crypto.randomBytes(32).toString("hex");
let brainReady = false;
let currentSettings: StoredSettings = loadSettings();

function ensureLunaDir(): void {
  fs.mkdirSync(LUNA_DIR, { recursive: true });
}

function loadSettings(): StoredSettings {
  try {
    const raw = fs.readFileSync(SETTINGS_PATH, "utf-8");
    const merged: StoredSettings = { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
    let migrated = false;
    if (merged.provider === "gemini:gemini-2.5-flash") {
      merged.provider = "gemini:gemini-3.8-flash";
      migrated = true;
    }
    if (merged.liveProvider === "gemini-live:gemini-live-1") {
      merged.liveProvider = "gemini-live:gemini-3.8-live";
      migrated = true;
    }
    if (merged.stt === "gemini:gemini-2.5-flash") {
      merged.stt = "gemini:gemini-3.5-flash-lite";
      migrated = true;
    }
    if (migrated) {
      saveSettingsFile(merged);
    }
    return merged;
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

function saveSettingsFile(s: StoredSettings): void {
  ensureLunaDir();
  fs.writeFileSync(SETTINGS_PATH, JSON.stringify(s, null, 2), "utf-8");
}

function loadSecrets(): SecretsMap {
  try {
    if (!fs.existsSync(SECRETS_PATH)) return {};
    const buf = fs.readFileSync(SECRETS_PATH);
    if (safeStorage.isEncryptionAvailable()) {
      return JSON.parse(safeStorage.decryptString(buf));
    }
    return JSON.parse(buf.toString("utf-8"));
  } catch {
    return {};
  }
}

function saveSecrets(next: SecretsMap): void {
  ensureLunaDir();
  const json = JSON.stringify(next);
  if (safeStorage.isEncryptionAvailable()) {
    fs.writeFileSync(SECRETS_PATH, safeStorage.encryptString(json));
  } else {
    fs.writeFileSync(SECRETS_PATH, json, "utf-8");
  }
}

function publicSettings() {
  const sec = loadSecrets();
  return {
    ...currentSettings,
    hasGeminiKey: Boolean(sec.GEMINI_API_KEY || process.env.GEMINI_API_KEY),
    hasOpenAIKey: Boolean(sec.OPENAI_API_KEY || process.env.OPENAI_API_KEY),
    hasOpenRouterKey: Boolean(sec.OPENROUTER_API_KEY || process.env.OPENROUTER_API_KEY),
  };
}

function createTrayIcon(): Electron.NativeImage {
  const iconPath = path.join(__dirname, "..", "assets", "tray-icon.png");
  if (fs.existsSync(iconPath)) {
    return nativeImage.createFromPath(iconPath);
  }
  return nativeImage.createEmpty();
}

function waitForPort(port: number, timeoutMs = 15000): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve) => {
    const attempt = () => {
      const sock = net.createConnection({ host: "127.0.0.1", port });
      sock.once("connect", () => {
        sock.destroy();
        resolve(true);
      });
      sock.once("error", () => {
        sock.destroy();
        if (Date.now() > deadline) {
          resolve(false);
        } else {
          setTimeout(attempt, 250);
        }
      });
    };
    attempt();
  });
}

function tryBindPort(port: number): Promise<number | null> {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.once("error", () => resolve(null));
    server.listen({ host: "127.0.0.1", port }, () => {
      const addr = server.address();
      const bound = typeof addr === "object" && addr ? addr.port : port;
      server.close(() => resolve(bound));
    });
  });
}

async function pickFreePort(preferred: number): Promise<number> {
  if (preferred > 0) {
    const got = await tryBindPort(preferred);
    if (got !== null) return got;
  }
  const fallback = await tryBindPort(0);
  return fallback ?? preferred;
}

function killProcessTree(proc: ChildProcess): void {
  const pid = proc.pid;
  if (!pid) return;
  if (process.platform === "win32") {
    try {
      spawn("taskkill", ["/PID", String(pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
      return;
    } catch {
      // fall through to proc.kill()
    }
  }
  try {
    proc.kill();
  } catch {
    // ignore already-exited process
  }
}

function stopSubprocesses(): void {
  if (hostProc) {
    killProcessTree(hostProc);
    hostProc = null;
  }
  if (brainProc) {
    killProcessTree(brainProc);
    brainProc = null;
  }
  brainReady = false;
}

async function startBrainAndHost(): Promise<{ ok: boolean; error?: string }> {
  const hadProcs = Boolean(hostProc || brainProc);
  stopSubprocesses();
  if (hadProcs) {
    await new Promise((r) => setTimeout(r, 250));
  }
  activeBrainPort = await pickFreePort(PREFERRED_BRAIN_PORT);
  activeUiPort = await pickFreePort(PREFERRED_UI_PORT === activeBrainPort ? 0 : PREFERRED_UI_PORT);

  const pythonExe = fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : "python";
  const secrets = loadSecrets();

  ownerToken = crypto.randomBytes(32).toString("hex");
  uiToken = crypto.randomBytes(32).toString("hex");

  const hasGemini = Boolean(secrets.GEMINI_API_KEY || process.env.GEMINI_API_KEY);
  const hasOpenAI = Boolean(secrets.OPENAI_API_KEY || process.env.OPENAI_API_KEY);
  const hasOpenRouter = Boolean(secrets.OPENROUTER_API_KEY || process.env.OPENROUTER_API_KEY);

  let effectiveProvider = currentSettings.provider;
  let effectiveDecider = currentSettings.decider;
  let effectiveStt = currentSettings.stt;

  if (!hasGemini && effectiveProvider.startsWith("gemini")) {
    if (hasOpenRouter) effectiveProvider = "openrouter:anthropic/claude-haiku-5.5";
    else if (hasOpenAI) effectiveProvider = "openai:gpt-6-luna";
    else effectiveProvider = "fake:demo";
  }
  if (!hasGemini && effectiveDecider.startsWith("gemini")) {
    effectiveDecider = hasOpenAI ? "openai:gpt-6-luna" : "local";
  }
  if (!hasGemini && effectiveStt.startsWith("gemini")) {
    effectiveStt = hasOpenAI ? "openai:gpt-4o-mini-transcribe" : "whisper-local";
  }

  let effectiveGrounder = "";
  if (effectiveProvider.startsWith("ollama:")) {
    effectiveGrounder = effectiveProvider;
  } else if (effectiveProvider.startsWith("gemini:")) {
    effectiveGrounder = "gemini:gemini-3.5-flash-lite";
  } else if (effectiveProvider.startsWith("openai:") || effectiveProvider.startsWith("openrouter:")) {
    effectiveGrounder = effectiveProvider;
  }

  const brainEnv: NodeJS.ProcessEnv = {
    ...process.env,
    FREEFALL_OWNER_TOKEN: ownerToken,
    FREEFALL_GROUNDER: effectiveGrounder,
    FREEFALL_MAX_TURNS: "25",
    FREEFALL_MAX_SECONDS: "300",
    FREEFALL_MAX_TOKENS: "1200",
    PYTHONUNBUFFERED: "1",
  };
  if (secrets.GEMINI_API_KEY) brainEnv.GEMINI_API_KEY = secrets.GEMINI_API_KEY;
  if (secrets.OPENAI_API_KEY) brainEnv.OPENAI_API_KEY = secrets.OPENAI_API_KEY;
  if (secrets.OPENROUTER_API_KEY) brainEnv.OPENROUTER_API_KEY = secrets.OPENROUTER_API_KEY;

  const brainArgs = [
    "-I",
    "-B",
    "-m",
    "freefall.cli",
    "serve",
    "--host",
    "127.0.0.1",
    "--port",
    String(activeBrainPort),
    "--only-named-hosted",
    "--provider",
    effectiveProvider,
    "--decider",
    effectiveDecider,
    "--stt",
    effectiveStt,
  ];

  brainProc = spawn(pythonExe, brainArgs, {
    cwd: REPO_ROOT,
    env: brainEnv,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  appendLog(
    "launcher",
    `starting brain port=${activeBrainPort} uiPort=${activeUiPort} provider=${effectiveProvider} grounder=${effectiveGrounder} decider=${effectiveDecider} stt=${effectiveStt}`
  );
  brainProc.stderr?.on("data", (d) => {
    const text = String(d).trim();
    if (text) {
      console.log("[brain]", text);
      appendLog("brain", text);
    }
  });
  brainProc.stdout?.on("data", (d) => {
    const text = String(d).trim();
    if (text) appendLog("brain", text);
  });

  const up = await waitForPort(activeBrainPort, 15000);
  if (!up) {
    appendLog("launcher", `brain failed to listen on port ${activeBrainPort}`);
    return { ok: false, error: "Brain did not start on port " + activeBrainPort };
  }

  const hostEnv: NodeJS.ProcessEnv = {
    ...process.env,
    FREEFALL_OWNER_TOKEN: ownerToken,
    LUNA_UI_TOKEN: uiToken,
    PYTHONUNBUFFERED: "1",
  };
  const hostArgs = [
    "-B",
    "-m",
    "freefall.luna_host",
    "--brain",
    `ws://127.0.0.1:${activeBrainPort}/v1/session`,
    "--ui-port",
    String(activeUiPort),
    "--mode",
    currentSettings.mode,
    "--speed",
    currentSettings.speed,
  ];
  if (!currentSettings.driveConsent) hostArgs.push("--no-drive-consent");
  if (currentSettings.fullIndependence) hostArgs.push("--no-confirmations");

  hostProc = spawn(pythonExe, hostArgs, {
    cwd: REPO_ROOT,
    env: hostEnv,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  hostProc.stderr?.on("data", (d) => {
    const text = String(d).trim();
    if (text) {
      console.log("[host]", text);
      appendLog("host", text);
    }
  });
  hostProc.stdout?.on("data", (d) => {
    const text = String(d).trim();
    if (text) appendLog("host", text);
  });

  await waitForPort(activeUiPort, 10000);
  brainReady = true;

  const bridge = {
    uiPort: activeUiPort,
    uiToken,
    brainUrl: `ws://127.0.0.1:${activeBrainPort}/v1/session`,
    brainReady: true,
  };
  pillWindow?.webContents.send("bridge:ready", bridge);
  return { ok: true };
}

function createOverlayWindow(): void {
  const primary = screen.getPrimaryDisplay();
  const { x, y, width, height } = primary.bounds;
  overlayWindow = new BrowserWindow({
    x,
    y,
    width,
    height,
    frame: false,
    transparent: true,
    resizable: false,
    movable: false,
    skipTaskbar: true,
    focusable: false,
    hasShadow: false,
    alwaysOnTop: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  // Exclude L.U.N.A. overlay from screen capture (Windows WDA_EXCLUDEFROMCAPTURE)
  overlayWindow.setContentProtection(true);
  overlayWindow.setAlwaysOnTop(true, "screen-saver");
  overlayWindow.setIgnoreMouseEvents(true, { forward: true });
  overlayWindow.loadFile(path.join(__dirname, "..", "dist", "overlay.html"));
}

function createPillWindow(): void {
  const primary = screen.getPrimaryDisplay();
  const pillW = 680;
  const pillH = 128;
  const x = Math.round(primary.workArea.x + (primary.workArea.width - pillW) / 2);
  const y = primary.workArea.y + 20;

  pillWindow = new BrowserWindow({
    x,
    y,
    width: pillW,
    height: pillH,
    frame: false,
    transparent: true,
    resizable: false,
    skipTaskbar: true,
    hasShadow: false,
    alwaysOnTop: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  // Exclude L.U.N.A. floating bar from screen capture (Windows WDA_EXCLUDEFROMCAPTURE)
  pillWindow.setContentProtection(true);
  pillWindow.setAlwaysOnTop(true, "screen-saver");
  pillWindow.loadFile(path.join(__dirname, "..", "dist", "pill.html"));
}

function togglePill(): void {
  if (!pillWindow) return;
  if (pillWindow.isVisible() && pillWindow.isFocused()) {
    pillWindow.hide();
  } else {
    pillWindow.show();
    pillWindow.focus();
    pillWindow.webContents.send("pill:shown");
  }
}

function createTray(): void {
  tray = new Tray(createTrayIcon());
  tray.setToolTip("L.U.N.A. (Ctrl+Space)");
  const rebuild = () => {
    const menu = Menu.buildFromTemplate([
      { label: "Summon L.U.N.A. (Ctrl+Space)", click: () => togglePill() },
      { label: "Toggle live voice mode", click: () => pillWindow?.webContents.send("tray:action", "toggle-live") },
      { type: "separator" },
      {
        label: "Mode",
        submenu: (["guide", "drive", "background", "dry-run"] as const).map((m) => ({
          label: m.charAt(0).toUpperCase() + m.slice(1),
          type: "radio" as const,
          checked: currentSettings.mode === m,
          click: () => {
            currentSettings.mode = m;
            saveSettingsFile(currentSettings);
            pillWindow?.webContents.send("tray:action", "mode", m);
            rebuild();
          },
        })),
      },
      { label: "Clear screen annotations", click: () => pillWindow?.webContents.send("tray:action", "clear-draw") },
      { label: "Settings...", click: () => { pillWindow?.show(); pillWindow?.focus(); pillWindow?.webContents.send("tray:action", "settings"); } },
      { type: "separator" },
      { label: "Quit L.U.N.A.", click: () => app.quit() },
    ]);
    tray?.setContextMenu(menu);
  };
  rebuild();
  tray.on("click", () => togglePill());
}

function registerIPC(): void {
  ipcMain.handle("settings:get", () => publicSettings());
  ipcMain.handle("settings:save", async (_ev, patch: Partial<StoredSettings>, secrets?: { geminiKey?: string; openaiKey?: string; openrouterKey?: string }) => {
    currentSettings = { ...currentSettings, ...patch };
    saveSettingsFile(currentSettings);
    if (secrets) {
      const existing = loadSecrets();
      if (secrets.geminiKey !== undefined) existing.GEMINI_API_KEY = secrets.geminiKey.trim() || undefined;
      if (secrets.openaiKey !== undefined) existing.OPENAI_API_KEY = secrets.openaiKey.trim() || undefined;
      if (secrets.openrouterKey !== undefined) existing.OPENROUTER_API_KEY = secrets.openrouterKey.trim() || undefined;
      saveSecrets(existing);
    }
    return publicSettings();
  });
  ipcMain.handle("bridge:get", () => ({
    uiPort: activeUiPort,
    uiToken,
    brainUrl: `ws://127.0.0.1:${activeBrainPort}/v1/session`,
    brainReady,
  }));
  ipcMain.handle("brain:restart", () => startBrainAndHost());
  ipcMain.on("pill:resize", (_ev, height: number) => {
    if (!pillWindow) return;
    const clamped = Math.max(88, Math.min(720, Math.round(height)));
    const [w] = pillWindow.getSize();
    pillWindow.setSize(w, clamped);
  });
  ipcMain.on("pill:hide", () => pillWindow?.hide());
  ipcMain.on("overlay:ignore-mouse", (_ev, ignore: boolean) => {
    overlayWindow?.setIgnoreMouseEvents(ignore, ignore ? { forward: true } : undefined);
  });
  ipcMain.on("overlay:event", (_ev, msg: Record<string, unknown>) => {
    // Relay between Pill and Overlay windows
    overlayWindow?.webContents.send("overlay:event", msg);
    if (msg.type === "confirm.reply" || msg.type === "answer.copy") {
      pillWindow?.webContents.send("overlay:event", msg);
    }
  });
  ipcMain.on("shell:open", (_ev, url: string) => {
    if (url.startsWith("https://") || url.startsWith("http://")) {
      shell.openExternal(url);
    }
  });
  ipcMain.on("clipboard:write", (_ev, text: string) => clipboard.writeText(text));
  ipcMain.on("app:quit", () => app.quit());
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (pillWindow) {
      if (!pillWindow.isVisible()) pillWindow.show();
      pillWindow.focus();
      pillWindow.webContents.send("pill:shown");
    }
  });

  app.whenReady().then(async () => {
    try {
      ensureLunaDir();
      fs.writeFileSync(LOG_PATH, `[${new Date().toISOString()}] [launcher] L.U.N.A. started\n`, "utf-8");
    } catch {
      // ignore
    }
    registerIPC();
    createOverlayWindow();
    createPillWindow();
    createTray();
    globalShortcut.register("Control+Space", () => togglePill());
    await startBrainAndHost();
  });
}

app.on("before-quit", () => {
  globalShortcut.unregisterAll();
  stopSubprocesses();
});

app.on("window-all-closed", () => {
  // Keep alive in tray on Windows
});
