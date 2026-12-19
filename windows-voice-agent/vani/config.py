"""Settings, read from windows-voice-agent/.env (bring your own key)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    api_key: str
    base_url: str | None
    model: str
    backup: tuple | None  # (api_key, base_url, model) used when the main AI fails or stalls
    smart: tuple | None  # (api_key, base_url, model): the stronger brain for hard or stuck tasks (GPT-6.3 Astra)
    whisper_model: str
    whisper_device: str
    language: str | None
    hotkey: str
    wake_word: bool
    listen_engine: str
    listen_model: str
    followup: float
    awake_s: float  # after "Vani", commands need no wake word for this long (each command restarts it)
    translate_model: str
    stop_hotkey: str
    cdp_port: int
    max_steps: int
    voice_rate: int
    gemini_key: str
    gemini_tts_model: str
    gemini_voice: str
    voice_style: str
    voice_engine: str
    speak: bool
    confirm_risky: bool
    browser: str
    chrome_profile: str
    bridge_port: int
    talk: bool = True             # awake, Vani holds one live voice conversation (Gemini Live)
    talk_model: str = "gemini-4-live"
    talk_idle_s: float = 900      # the conversation ends after this long without talking to Vani


def load_config() -> Config:
    load_dotenv(ROOT / ".env")
    env = os.environ.get
    gemini = (env("GEMINI_API_KEY"), "https://generativelanguage.googleapis.com/v1beta/openai/", env("GEMINI_MODEL") or "auto")
    other_key = env("VANI_API_KEY") or env("OPENAI_API_KEY") or ""
    other = (other_key, env("VANI_BASE_URL") or None, env("VANI_MODEL") or "auto")
    provider = (env("VANI_PROVIDER") or ("gemini" if gemini[0] else "openai")).lower()
    main, backup = (gemini, other) if provider == "gemini" else (other, gemini)
    if not main[0]:
        main, backup = backup, None
    if backup and not backup[0]:
        backup = None
    api_key, base_url, model = main
    return Config(
        api_key=api_key,
        base_url=base_url,
        model=model,
        backup=backup,
        smart=((env("OPENAI_API_KEY"), None, env("VANI_SMART_MODEL", "gpt-6.3-astra"))
               if env("OPENAI_API_KEY") and env("VANI_SMART_MODEL", "gpt-6.3-astra").lower() not in ("", "off") else None),
        whisper_model=env("VANI_WHISPER_MODEL", "small"),
        whisper_device=env("VANI_WHISPER_DEVICE", "auto"),
        language=env("VANI_LANGUAGE", "en") or None,
        hotkey=env("VANI_HOTKEY", "ctrl+alt+space"),
        wake_word=(env("VANI_WAKE_WORD") or "true").lower() in ("1", "true", "yes", "on"),
        listen_engine="local" if (env("VANI_LISTEN") or "gemini").lower() in ("local", "whisper") else "gemini",
        listen_model=env("GEMINI_LIVE_MODEL") or "auto",
        followup=float(env("VANI_FOLLOWUP") or 10),
        awake_s=float(env("VANI_AWAKE_MINUTES") or 60) * 60,
        translate_model=env("GEMINI_TRANSLATE_MODEL") or "gemini-3.5-flash-lite",
        stop_hotkey=env("VANI_STOP_HOTKEY", "ctrl+alt+x"),
        cdp_port=int(env("VANI_CDP_PORT", "9222")),
        max_steps=int(env("VANI_MAX_STEPS", "25")),
        voice_rate=int(env("VANI_VOICE_RATE", "1")),
        gemini_key=env("GEMINI_API_KEY") or "",
        gemini_tts_model=env("GEMINI_TTS_MODEL") or "auto",
        gemini_voice=env("GEMINI_VOICE") or "Kore",
        voice_style=env("VANI_VOICE_STYLE") or "",
        voice_engine=(env("VANI_VOICE") or "gemini").lower(),
        speak=(env("VANI_SPEAK") or "false").lower() in ("1", "true", "yes", "on"),
        confirm_risky=(env("VANI_CONFIRM") or "false").lower() in ("1", "true", "yes", "on"),
        browser=(env("VANI_BROWSER") or "everyday").lower(),
        chrome_profile=env("VANI_CHROME_PROFILE") or "",
        bridge_port=int(env("VANI_BRIDGE_PORT", "47821")),
        talk=(env("VANI_TALK") or "true").lower() in ("1", "true", "yes", "on") and bool(env("GEMINI_API_KEY")),
        talk_model=env("VANI_TALK_MODEL") or "gemini-4-live",
        talk_idle_s=float(env("VANI_TALK_IDLE_MINUTES") or 15) * 60,
    )


def _resolve(api_key: str, base_url: str | None, model: str) -> str:
    if model != "auto":
        return model
    if base_url and "googleapis" in base_url:
        from .gemini import list_models, pick_latest
        try:
            return pick_latest(list_models(api_key), "chat") or "gemini-flash-latest"
        except Exception as e:
            print(f"[config] could not list Gemini models: {e}")
            return "gemini-flash-latest"
    if not base_url:  # OpenAI: newest gpt-N.N-mini
        import re
        from openai import OpenAI
        try:
            ids = [m.id for m in OpenAI(api_key=api_key, timeout=15).models.list().data]
            minis = [i for i in ids if re.fullmatch(r"gpt-\d+(\.\d+)?-mini", i)]
            ver = lambda i: tuple(int(x) for x in re.findall(r"\d+", i))
            return max(minis, key=ver) if minis else "gpt-4o-mini"
        except Exception as e:
            print(f"[config] could not list OpenAI models: {e}")
            return "gpt-4o-mini"
    return model


def resolve_models(cfg: Config) -> Config:
    """Replace "auto" with the newest models these keys can use."""
    cfg.model = _resolve(cfg.api_key, cfg.base_url, cfg.model)
    if cfg.backup:
        k, u, m = cfg.backup
        cfg.backup = (k, u, _resolve(k, u, m))
    if cfg.gemini_key and cfg.listen_model == "auto":
        from .listener import pick_live_model
        cfg.listen_model = pick_live_model(cfg.gemini_key)
    if cfg.gemini_key and cfg.gemini_tts_model == "auto":
        from .gemini import list_models, pick_latest
        try:
            cfg.gemini_tts_model = pick_latest(list_models(cfg.gemini_key), "tts") or "gemini-2.5-flash-preview-tts"
        except Exception:
            cfg.gemini_tts_model = "gemini-2.5-flash-preview-tts"
    print(f"[config] AI: {cfg.model}" + (f" | backup: {cfg.backup[2]}" if cfg.backup else "")
          + (f" | voice: {cfg.gemini_tts_model} | listening: {cfg.listen_model + ' (live)' if cfg.listen_engine == 'gemini' else 'whisper (this PC)'}" if cfg.gemini_key else ""))
    return cfg


def make_browser(cfg: Config):
    """everyday = the user's own Chrome through the Vani Bridge extension; separate = Vani's own Chrome window."""
    if cfg.browser == "separate":
        from .browser import Browser
        return Browser(cfg.cdp_port)
    from .everyday_chrome import EverydayChrome
    return EverydayChrome(cfg.bridge_port, cfg.chrome_profile)


def save_setting(name: str, value: str) -> None:
    """Write one NAME=value line into .env (used by the tray menu)."""
    import re
    path = ROOT / ".env"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f"{name}={value}"
    if re.search(rf"^{re.escape(name)}=.*$", text, re.M):
        text = re.sub(rf"^{re.escape(name)}=.*$", lambda _: line, text, flags=re.M)
    else:
        text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8")
    os.environ[name] = value
