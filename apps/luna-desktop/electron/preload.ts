import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("luna", {
  getSettings: () => ipcRenderer.invoke("settings:get"),
  saveSettings: (patch: Record<string, unknown>, secrets?: Record<string, string>) =>
    ipcRenderer.invoke("settings:save", patch, secrets),
  getBridgeInfo: () => ipcRenderer.invoke("bridge:get"),
  restartBrain: () => ipcRenderer.invoke("brain:restart"),
  resizePill: (height: number) => ipcRenderer.send("pill:resize", height),
  hidePill: () => ipcRenderer.send("pill:hide"),
  setOverlayIgnoreMouse: (ignore: boolean) => ipcRenderer.send("overlay:ignore-mouse", ignore),
  sendOverlayEvent: (msg: Record<string, unknown>) => ipcRenderer.send("overlay:event", msg),
  onOverlayEvent: (cb: (msg: Record<string, unknown>) => void) => {
    const handler = (_ev: unknown, msg: Record<string, unknown>) => cb(msg);
    ipcRenderer.on("overlay:event", handler);
    return () => ipcRenderer.removeListener("overlay:event", handler);
  },
  onHostBridgeReady: (cb: (info: Record<string, unknown>) => void) => {
    const handler = (_ev: unknown, info: Record<string, unknown>) => cb(info);
    ipcRenderer.on("bridge:ready", handler);
    return () => ipcRenderer.removeListener("bridge:ready", handler);
  },
  onPillShown: (cb: () => void) => {
    const handler = () => cb();
    ipcRenderer.on("pill:shown", handler);
    return () => ipcRenderer.removeListener("pill:shown", handler);
  },
  onTrayAction: (cb: (action: string, value?: string) => void) => {
    const handler = (_ev: unknown, action: string, value?: string) => cb(action, value);
    ipcRenderer.on("tray:action", handler);
    return () => ipcRenderer.removeListener("tray:action", handler);
  },
  openExternal: (url: string) => ipcRenderer.send("shell:open", url),
  copyText: (text: string) => ipcRenderer.send("clipboard:write", text),
  quit: () => ipcRenderer.send("app:quit"),
});
