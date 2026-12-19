# Vani: voice-controlled assistant for Windows

*Plan v0.1, 17 Dec 2026. Nothing is built yet: this is the plan we agree before writing code.*

## 1. What Vani is

Vani ("voice") is a Windows app that sits in the system tray, listens for "Hey Vani", and
carries out spoken commands by operating the user's apps: Chrome, Office, PDFs, video editors
and the rest of Windows.

**Why it should exist:** tools like OpenAI's Sky are expensive and rationed (reported at about
₹10,000 a month on the Pro plan, with limited hours a week) and Mac-first. Vani aims to be:

- **Cheap.** Voice runs on the user's PC, the AI reads text instead of screenshots, and users can
  bring their own API key.
- **Always available.** It's always listening from the tray, with no usage caps of our own.
- **Windows-first.** It works with any app that Windows can describe, and falls back to looking
  at the screen when it can't.

## 2. First users and tasks (us first, then the market)

We build it for our own daily use first. The first tasks are:

| # | Task | Example command | How Vani does it |
|---|------|-----------------|------------------|
| 1 | Browse and work in Chrome | "Open Upwork and show me new React jobs from today" | Chrome DevTools Protocol |
| 2 | Upwork job hunting | "Read me the top 5 jobs, draft a proposal for the second one" | Chrome, plus the AI drafts the text. **The user reviews and clicks Submit.** |
| 3 | Documents | "Create a 5-slide PPT on our pricing", "Merge these two PDFs" | Edit the files directly (python-pptx, python-docx, pypdf), with no clicking |
| 4 | Wondershare Filmora | "Cut the first 10 seconds and add the intro clip" | Menus through UI Automation; timeline through screenshots (hardest case) |
| 5 | General Windows | "Open Settings and turn on dark mode", "Find last week's invoice" | UI Automation |

## 3. How it works

```
 Mic ─► Wake word ─► Speech-to-text ─► AGENT LOOP ─► Text-to-speech ─► Speaker
       (openWakeWord)  (faster-whisper,   │
        local, free)    local, GPU/CPU)   ▼
                              ┌───────── Router: cheapest way to see and act ─────────┐
                              │                                                        │
                    1. File APIs          2. Chrome (CDP)       3. UI Automation     4. Vision fallback
                    Word/PPT/PDF/Excel    DOM + accessibility   Windows control tree  cropped screenshot
                    edited directly       tree, real clicks     Invoke/Value patterns + mouse/keyboard
                    (no UI at all)        and typing            (no mouse needed)     (only when 1-3 fail)
```

### 3.1 Voice (on the PC, free)
- **Wake word:** openWakeWord with a custom "Hey Vani" model, plus a push-to-talk hotkey as a backup.
- **Speech-to-text:** faster-whisper. Use `small`/`medium` on GPUs like a GTX 1660 Ti and
  `base`/`small` on CPU-only laptops. Optional cloud speech-to-text for weak PCs.
- **Text-to-speech:** start with the built-in Windows voices (free, instant), then try Piper or
  Kokoro for a nicer local voice.
- **Languages:** English first; Hindi and Hinglish to test early, because Whisper handles them.

### 3.2 Seeing the screen without screenshots
- **UI Automation (UIA):** Windows exposes every standard app's interface as a tree (window →
  toolbar → button "Save"). We read it, keep only visible and interactive elements, and send the
  AI a short text list:
  `[12] Button "Save"  [13] Edit "File name"  [14] MenuItem "Export"`.
  Target: **under 3k tokens per step**, compared with a full screenshot.
- **Chrome:** connect over the DevTools Protocol and use the page's accessibility tree the same way.
  Chrome blocks remote debugging on the default profile, so Vani uses its **own Chrome profile**
  that the user signs into once.
- **Vision fallback:** only for areas the tree can't see (the Filmora timeline, canvases, games).
  Capture just that window or region, number the clickable spots on it, and send that.

### 3.3 Acting
- UIA patterns first (Invoke, Value, Toggle, Select, Scroll). These work without moving the
  user's mouse.
- CDP input events in Chrome.
- SendInput/PostMessage mouse and keyboard as the last resort.

### 3.4 The agent loop
1. Turn the spoken command into a goal.
2. Observe: get the tree (or screenshot) of the active app.
3. A cheap, fast model picks **one** action from a fixed tool list (click, type, scroll, open app,
   run skill...).
4. Do the action, observe again, and check that it worked. Retry or re-plan if it didn't.
5. Speak a short status ("Done, 5 jobs found").

**Skills:** known flows (Upwork search, merge PDFs, build PPT) are saved as recipes, so they run
fast and cheap instead of being worked out again each time.

### 3.5 Safety (must have before anyone else uses it)
- Vani always asks out loud before **send, submit, post, buy, pay, delete**: "Submit this proposal? Say yes."
- It never types passwords or card details. The user does that.
- A visible "Vani is acting" overlay, and a hotkey or "Vani stop" that halts everything instantly.
- A local log of every action.
- **Upwork note:** Upwork's terms restrict bots and automated activity on the site. Vani should help
  read and draft, with a human approving every proposal, and should never mass-apply automatically,
  to keep accounts safe.

## 4. AI models: bring your own key
- **Settings screen:** the user pastes a key for OpenAI, Anthropic, Google Gemini or OpenRouter, or
  points Vani at a local Ollama model (free, private, slower).
- **Default:** the provider's small, fast model for each step, escalating to a bigger model only
  when a step fails twice.
- Keys are stored with Windows Credential Manager (DPAPI), never in plain text.
- Cost is shown per task, so users can see what they're spending.

## 5. Tech stack (proposal)

| Part | Choice | Why |
|------|--------|-----|
| Core / agent | Python 3.12 (already set up in `.venv`) | All the UIA, voice and AI libraries are Python; fastest to build |
| Tray app and settings UI | PySide6 (Qt) | Native-looking tray, settings and overlay in the same language |
| Chrome control | CDP via `playwright` (connect-over-CDP) | Reliable, well-documented |
| Files | python-docx, python-pptx, pypdf, openpyxl | Direct editing with no UI |
| Packaging | Nuitka or PyInstaller, then an Inno Setup installer | One `.exe` setup for users |
| Code signing | EV/OV certificate | Avoids Windows SmartScreen "unknown publisher" warnings |
| Updates | Auto-update from our server or GitHub Releases | |

*Alternative:* a C# (WPF) shell with a Python core, if we want a more polished native UI later.

## 6. Build phases

| Phase | What | Done when |
|-------|------|-----------|
| **0. Spikes** (≈1 week) | Dump the UIA tree of Chrome, Filmora, Word and Explorer; measure speech-to-text speed; connect to Chrome over CDP | We know which apps the tree covers and how fast voice is |
| **1. Voice + Chrome MVP** | Tray app, wake word, speech-to-text, agent loop, Chrome via CDP, BYOK settings | "Hey Vani, open Upwork and read me new jobs" works end to end |
| **2. Windows apps** | UIA perception and actions, open/switch apps, safety confirmations, stop hotkey | Settings, Explorer and Notepad tasks work by voice |
| **3. Documents** | Skills for PPT, Word, PDF and Excel | "Make a 5-slide deck on X" produces the file |
| **4. Vision fallback** | Region screenshots plus numbered targets, for Filmora | Basic Filmora trims and inserts work |
| **5. Ship** | Installer, signing, auto-update, onboarding, licence keys | A stranger can download, install and use it |
| **6. Launch** | Website, videos, pricing, feedback loop | First paying users |

## 7. Going to market (first draft)
- **Who:** freelancers (Upwork/Fiverr), small businesses, content creators, office workers, and
  people who'd rather speak than click (including accessibility users).
- **Pricing idea:**
  - **Free:** bring your own key, core features.
  - **Pro (low monthly ₹ price):** hosted AI included (no key needed), premium voices, skill
    library, priority updates.
  - **Business:** team skills, central settings, support.
- **Channels:** our own YouTube build-in-public videos (we're recording these sessions), short demo
  clips, Product Hunt, freelancer communities, and the Microsoft Store.
- **Competitors to watch:** OpenAI Sky (Mac), Microsoft Copilot on Windows, open-source Windows-Use
  and agent-desktop. Our edge is price, voice-first design, Windows-first, and BYOK.

## 8. Open decisions
1. **UI stack:** all-Python (PySide6) for speed, or a C# shell for polish?
2. **Languages at launch:** English only, or English + Hindi/Hinglish?
3. **Default AI:** which provider do we test with first? Do we offer local Ollama from day one?
4. **Upwork scope:** read, filter and draft only, with the human submitting (recommended)?
5. **Pricing:** target ₹ price for Pro, and do we want a free tier?
6. **Offline mode:** must Vani work with no internet (local model only), or is internet required?
