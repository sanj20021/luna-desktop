# L.U.N.A. (`luna-desktop`)

**L.U.N.A.** (Literally underpaid night-shift assistant)

An open-source, Skydive-inspired voice and screen AI desktop companion for **Windows**, built on top of the MIT-licensed [Freefall](https://github.com/walidboulanouar/freefall) brain.

L.U.N.A. can see your screen, hear you speak, move her own glowing cursor, click and smoothly drag sliders or knobs (built for DAWs like FL Studio, Ableton Live, and Reaper), circle and annotate UI controls to teach you step by step, and display floating Markdown research answer cards, all summoned anywhere with **`Ctrl+Space`**.

## Key features

- **Floating command pill (`Ctrl+Space`):** Sleek dark-glass always-on-top bar excluded from screen capture (`WDA_EXCLUDEFROMCAPTURE`) so L.U.N.A. never sees her own UI.
- **Dedicated L.U.N.A. cursor and click-through overlay:** Smooth spring-animated agent pointer with state rings, click ripples, and drag trails.
- **DAW teaching and annotation suite (`Guide` mode):** Circles, boxes, curved arrows, numbered step badges (`1`, `2`, `3`), animated pen/marker ink, glass callout cards, and formatted Markdown `answer` cards. Never clicks or types in Guide mode.
- **Hands-on control (`Drive` mode) and smooth DAW dragging:** Clicks, types (fast clipboard-preserved paste for long text), opens Windows apps, folders, and URLs, and performs smoothly interpolated multi-step drags for DAW knobs, faders, and timeline regions.
- **Self-driving takeover and killswitch:** Moving your mouse or typing while L.U.N.A. drives immediately pauses execution and releases held keys (*Paused: you have control*, with one-click Resume). Pressing **`Esc` once** clears annotations; pressing **`Esc` twice** hard-stops everything.
- **Mid-task conversational steering:** Speak or type corrections *while* L.U.N.A. is working (`input.steer`), and she stops stale steps and replans immediately on the newest screen frame.
- **Full-duplex voice with Gemini AI Pro:** One `GEMINI_API_KEY` (funded by Google AI Pro monthly AI Studio credits) powers Live voice+video mode (`gemini-live` / `gemini-duplex`), streaming planner (`gemini`), fast safety checker (`gemini-decision`), and speech-to-text (`gemini` or free local on-device `parakeet:v3`).
- **Windows DPAPI secret vault:** API keys are encrypted locally with Windows DPAPI via Electron `safeStorage` and injected only into the brain subprocess environment.

## Quick start (Windows)

### Prerequisites
- Python 3.13 and [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ and npm
- A `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/) (Google AI Pro subscribers can claim monthly API credits directly in AI Studio), or any supported provider key (OpenAI, Anthropic, OpenRouter, Ollama).

### Setup
```powershell
uv venv .venv --python 3.13
uv pip install --python .venv\Scripts\python.exe -e ".[dev,voice,local-stt]" comtypes
cd apps\luna-desktop
npm install
npm run build
```

### Launch
Run `luna.cmd` from the repo root, or:
```powershell
cd apps\luna-desktop
npm start
```

Press **`Ctrl+Space`** anywhere to summon L.U.N.A., paste your `GEMINI_API_KEY` in Settings (encrypted via Windows DPAPI), choose **Guide** (teach and annotate) or **Drive** (control mouse and keyboard), and ask.

## Modes and speed presets

| Mode | Behavior |
|---|---|
| **Guide** | Explains, points, circles, and annotates your screen (DAWs, menus, research). **Never clicks or types.** |
| **Drive** | Operates the real mouse and keyboard with smooth drags. Physical mouse or key input immediately pauses and yields control back to you. |
| **Background** | Acts inside a target app via UIAutomation where possible while minimizing disruption. |
| **Dry-run** | Plans and animates the L.U.N.A. cursor at targets without injecting any OS input. |

Speed tiers: **Deliberate** (350 ms hover preview), **Balanced** (100 ms hover preview), **Fast** (minimal delay and 4 fps burst capture).

## Running tests

```powershell
# Python brain, protocol spec, Windows fixes and host integration tests
.\.venv\Scripts\python.exe -m pytest -q

# Electron / React UI TypeScript check and production build
cd apps\luna-desktop
npx tsc --noEmit
npm run build
```

## Upstream attribution and license

L.U.N.A. is derived from **[Freefall](https://github.com/walidboulanouar/freefall)** (`MIT License`, `Copyright (c) 2026 Freefall contributors`).
Modifications and the L.U.N.A. Windows desktop companion are `Copyright (c) 2026 sanj20021`.

See [LICENSE](LICENSE) for full MIT license terms.
