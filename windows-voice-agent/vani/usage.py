"""What Vani's voice costs: every Gemini Live turn's tokens and price, to Langfuse and to a local daily file.

Gemini Live bills per token, by kind: audio heard, text (instructions, tool results, notes), audio spoken
and text written. Each turn's usageMetadata says how many of each; the price list below turns that into money.
Prices are per 1 million tokens in US dollars; set VANI_PRICE_* in .env when Google's price list changes.
The wake word (Whisper on this PC) costs nothing and is not listed.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

LOG = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani" / "cost.csv"
_lock = threading.Lock()


def _price(kind: str, default: float) -> float:
    try:
        return float(os.environ.get(f"VANI_PRICE_{kind}", default))
    except ValueError:
        return default


def prices() -> dict[str, float]:
    # Gemini Live list prices (native-audio models), USD per 1M tokens
    return {"audio_in": _price("AUDIO_IN", 3.00), "text_in": _price("TEXT_IN", 0.50),
            "audio_out": _price("AUDIO_OUT", 12.00), "text_out": _price("TEXT_OUT", 2.00)}


def _split(details: list | None, total: int) -> tuple[int, int]:
    """(audio + camera, text) tokens from a per-modality list. Camera pictures and video are billed like audio."""
    audio = sum(d.get("tokenCount", 0) for d in details or [] if d.get("modality") in ("AUDIO", "IMAGE", "VIDEO"))
    return audio, max(0, total - audio)


def live_turn(model: str, usage: dict, heard: str, said: str) -> float:
    """Record one Live turn. Returns its cost in USD."""
    p = prices()
    a_in, t_in = _split(usage.get("promptTokensDetails"), usage.get("promptTokenCount", 0))
    a_out, t_out = _split(usage.get("responseTokensDetails"), usage.get("responseTokenCount", 0))
    t_out += usage.get("thoughtsTokenCount", 0)
    cost = {"audio_in": a_in * p["audio_in"] / 1e6, "text_in": t_in * p["text_in"] / 1e6,
            "audio_out": a_out * p["audio_out"] / 1e6, "text_out": t_out * p["text_out"] / 1e6}
    total = sum(cost.values())
    with _lock:
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            new = not LOG.exists()
            with LOG.open("a", encoding="utf-8") as f:
                if new:
                    f.write("time,model,audio_in,text_in,audio_out,text_out,usd\n")
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{model},{a_in},{t_in},{a_out},{t_out},{total:.6f}\n")
        except OSError:
            pass
    camera = sum(d.get("tokenCount", 0) for d in usage.get("promptTokensDetails") or []
                 if d.get("modality") in ("IMAGE", "VIDEO"))
    _to_langfuse(model, heard, said, {"audio_in": a_in - camera, "camera_in": camera, "text_in": t_in,
                                      "audio_out": a_out, "text_out": t_out,
                                      "input": a_in + t_in, "output": a_out + t_out}, cost | {"total": total})
    return total


def _to_langfuse(model, heard, said, usage, cost):
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        return
    try:
        from langfuse import get_client
        lf = get_client()
        g = lf.start_observation(name="voice (Gemini Live)", as_type="generation", model=model,
                                 input=heard or "(no speech this turn)", output=said or "(no reply spoken)",
                                 usage_details=usage, cost_details=cost,
                                 metadata={"part": "voice conversation", "prices_per_1M_usd": prices()})
        g.end()
    except Exception as e:  # never let cost logging break the conversation
        print(f"[cost] langfuse: {type(e).__name__}: {str(e)[:120]}")


def agent_call(model: str, tokens_in: int, tokens_out: int, cached: int = 0) -> float:
    """One decision call by a job's agent (GPT-6.3 Astra or the Gemini fallback): into the same cost file, so the
    budget below covers the agent too. Prices per 1M tokens: VANI_PRICE_AGENT_IN / _OUT (set to the real list).
    `cached` input tokens came from the provider's prompt cache and cost a tenth (VANI_PRICE_AGENT_CACHED_SHARE)."""
    cached = max(0, min(int(cached or 0), tokens_in))
    share = _price("AGENT_CACHED_SHARE", 0.10)
    usd = ((tokens_in - cached + cached * share) * _price("AGENT_IN", 2.50)
           + tokens_out * _price("AGENT_OUT", 10.00)) / 1e6
    with _lock:
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            new = not LOG.exists()
            with LOG.open("a", encoding="utf-8") as f:
                if new:
                    f.write("time,model,audio_in,text_in,audio_out,text_out,usd\n")
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{model},0,{tokens_in},0,{tokens_out},{usd:.6f}\n")
        except OSError:
            pass
    return usd


# ---- the spending guard: hard limits, checked after every voice turn and before every wake ----
# 2026-12-19: camera pictures piled up in the remembered conversation and each turn re-billed all of them
# ($0.40 a turn, $15 in 30 minutes). These limits make that impossible to repeat silently.
def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def limits() -> dict:
    return {"day_usd": _env_float("VANI_DAILY_BUDGET", 3.0),        # voice + agent money per day, then she stops
            "hour_usd": _env_float("VANI_HOURLY_BUDGET", 1.0),      # per rolling hour
            "turn_usd": _env_float("VANI_TURN_WARN", 0.03),         # one turn above this is logged as a warning
            "turn_tokens": int(_env_float("VANI_LIVE_HARD_TOKENS", 40000))}  # remembered context above this: reset


def spent(seconds: float | None = None) -> float:
    """Voice money spent today (or in the last `seconds`)."""
    day, since = time.strftime("%Y-%m-%d"), time.time() - seconds if seconds else None
    usd = 0.0
    try:
        for line in LOG.read_text(encoding="utf-8").splitlines()[1:]:
            if not line.startswith(day):
                continue
            if since is not None and time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S")) < since:
                continue
            usd += float(line.rsplit(",", 1)[1])
    except (OSError, ValueError):
        pass
    return usd


def blocked() -> str:
    """Why Vani must not open a paid conversation now ('' = fine)."""
    lim = limits()
    day, hour = spent(), spent(3600)
    if day >= lim["day_usd"]:
        return f"today's budget is used up (${day:.2f} of ${lim['day_usd']:.2f}; VANI_DAILY_BUDGET)"
    if hour >= lim["hour_usd"]:
        return f"the hourly budget is used up (${hour:.2f} of ${lim['hour_usd']:.2f}; VANI_HOURLY_BUDGET)"
    return ""


def check_turn(usage: dict, cost: float) -> tuple[str, str]:
    """After a turn: ('ok'|'reset'|'stop', why). reset = forget the remembered conversation (start fresh);
    stop = close the paid conversation now."""
    lim = limits()
    why = blocked()
    if why:
        return "stop", why
    tokens = usage.get("promptTokenCount", 0)
    if tokens > lim["turn_tokens"]:
        return "reset", (f"one turn re-sent {tokens:,} remembered tokens (limit {lim['turn_tokens']:,}); "
                         "the conversation memory was cleared to keep turns cheap")
    if cost > lim["turn_usd"]:
        return "ok", f"expensive turn ${cost:.3f} ({tokens:,} tokens in)"
    return "ok", ""


def today() -> str:
    """Today's voice cost, in words."""
    day = time.strftime("%Y-%m-%d")
    usd, turns = 0.0, 0
    try:
        for line in LOG.read_text(encoding="utf-8").splitlines()[1:]:
            if line.startswith(day):
                usd += float(line.rsplit(",", 1)[1])
                turns += 1
    except (OSError, ValueError):
        pass
    return f"Voice today: {turns} turns, about ${usd:.3f} (Gemini Live; the wake word is free)."
