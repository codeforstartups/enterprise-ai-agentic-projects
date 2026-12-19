# Vani: voice assistant for Windows (Chrome-first MVP)

Press a hotkey, speak, and Vani does the task in Chrome and answers out loud.
See [PLAN.md](PLAN.md) for the full plan.

## Start

1. Paste your Gemini key into `.env` after `GEMINI_API_KEY=` (get one at https://aistudio.google.com/apikey).
2. Double-click **Vani** on the desktop, or run `.venv\Scripts\python.exe -m vani`.
   (Run `powershell -File make_shortcut.ps1` to recreate the desktop shortcut.)
3. The orb appears in the system tray. Press **Ctrl+Alt+Space** (or click the orb) and speak, for example:
   "Open Upwork and read me the newest React jobs."
4. **Ctrl+Alt+X** or the ■ button on the floating pill stops Vani straight away.

### One-time: connect your everyday Chrome
Vani works in your own Chrome, with your logins and tabs, through the small **Vani Bridge** extension:

1. In Chrome open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and choose `E:\enterprise-ai-agentic-projects\windows-voice-agent\chrome-extension`.
3. Done. The extension only talks to Vani on this PC (127.0.0.1), and Vani only accepts this extension.

While Vani is acting, Chrome shows a bar "Vani Bridge started debugging this browser" (that is how it
clicks and types for real). It goes away a minute after Vani finishes.
Prefer a separate Chrome window instead? Set `VANI_BROWSER=separate` in `.env`.

## Test without speaking

```
.venv\Scripts\python.exe -m vani --check            # Chrome + microphone, no key needed
.venv\Scripts\python.exe -m vani --text "open example.com and tell me the heading"
```

## What's in it

| File | What it does |
|------|--------------|
| `vani/everyday_chrome.py` | Works in your everyday Chrome through the Vani Bridge extension (default) |
| `chrome-extension/` | The Vani Bridge extension |
| `vani/browser.py` | Page reading (short numbered list of clickable elements, no screenshots) and the separate-window mode |
| `vani/agent.py` | The AI loop: one action per step, confirmation before risky clicks, refuses to type passwords |
| `vani/voice.py` | Microphone + Whisper speech-to-text on this PC (GPU when available), Windows voice output |
| `vani/overlay.py` | The floating status pill (orb, what Vani is doing, stop button) |
| `vani/app.py` | Tray app, hotkeys, and the background worker |
| `vani/config.py` | Settings from `.env` (Gemini, OpenAI, OpenRouter or a local Ollama model) |

## Safety
- Vani acts without asking. Set `VANI_CONFIRM=true` to make it ask before send/submit/pay/delete clicks.
- It never types passwords or card details, and stops for sign-ins and CAPTCHAs.
- For Upwork it finds and drafts; you approve each proposal.
