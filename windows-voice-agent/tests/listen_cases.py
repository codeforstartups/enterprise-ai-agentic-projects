"""Listening cases shared by the overnight soak test: speech with real pauses goes through the same
pipeline as the microphone (voice detector -> Gemini Live -> wake word -> sentence collector)."""
from __future__ import annotations

import os, tempfile, threading, time, wave

import numpy as np

from vani import app as vapp
from vani.config import load_config, resolve_models
from vani.listener import BLOCK, RATE, Listener, pick_live_model

cfg = resolve_models(load_config())
LIVE = pick_live_model(cfg.gemini_key) if cfg.listen_model == "auto" else cfg.listen_model


def make(text: str) -> np.ndarray:
    """16 kHz test speech: Gemini's voice if it answers, else the Windows voice."""
    try:
        from scipy.signal import resample_poly
        from vani.gemini import GeminiVoice
        pcm = GeminiVoice(cfg.gemini_key, cfg.gemini_tts_model, "Puck", "").synth(text)
        return resample_poly(pcm.astype(np.float32) / 32768, 2, 3).astype(np.float32)
    except Exception:
        import win32com.client
        path = os.path.join(tempfile.gettempdir(), "vani_soak.wav")
        fmt = win32com.client.Dispatch("SAPI.SpAudioFormat"); fmt.Type = 18  # 16 kHz 16-bit mono
        stream = win32com.client.Dispatch("SAPI.SpFileStream"); stream.Format = fmt
        stream.Open(path, 3)
        v = win32com.client.Dispatch("SAPI.SpVoice"); v.AudioOutputStream = stream; v.Speak(text); stream.Close()
        with wave.open(path) as w:
            return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def silence(s: float) -> np.ndarray:
    return (np.random.randn(int(RATE * s)) * 0.0015).astype(np.float32)


# (name, [(speech, pause after)], commands expected, words that must be in them, mode)
CASES = [
    ("pieces with pauses", [("Hey Vani, can you open", 0.8), ("GitHub and open", 0.7),
                            ("the project repository enterprise AI agent", 0)], 1, ["github", "enterprise"], ""),
    ("one sentence", [("Hey Vani, scroll down please.", 0)], 1, ["scroll"], ""),
    ("wake word after other talk", [("Okay, here we go. Hey Vani, open YouTube.", 0)], 1, ["youtube"], ""),
    ("two commands, long gap", [("Hey Vani, open GitHub.", 4.0), ("Hey Vani, scroll down.", 0)], 2, ["github"], ""),
    ("room talk without wake word", [("Can you open the project repository please.", 0)], 0, [], ""),
    ("Hindi", [("Hey Vani, mera Gmail kholo", 0.8), ("aur naye email dikhao", 0)], 1, [], ""),
    ("follow-up after a task", [("Select the first four emails and delete them.", 0)], 1, ["delete"], "after_task"),
    ("Hey Vani while busy", [("Hey Vani, open Claude Academy.", 0)], 1, ["claude"], "busy"),
    ("command while busy, no wake word", [("Can you open Gmail?", 0)], 1, ["gmail"], "busy"),
    ("short step while busy", [("Go to roadmap.", 0)], 1, ["road"], "busy"),
    ("room chat while busy ignored", [("So what fixes have been done so far?", 0)], 0, [], "busy"),
]


def run_case(case, clip=make) -> dict:
    name, parts, want_n, must, mode = case
    got: list[str] = []
    w = vapp.Worker(cfg, type("B", (), {"__getattr__": lambda s, n: type("S", (), {"emit": lambda *a: None})()})())
    w.mouth = type("M", (), {"_cache": {}, "say": lambda *a, **k: None, "stop": lambda *a: None,
                             "is_talking": lambda *a: False})()
    if mode == "after_task":
        w.follow_until = time.time() + 60
    if mode == "busy":
        w.busy.set()
        w.request_stop = lambda: got.append("STOPPED")

        class _Inbox:
            def put(self, cmd): got.append(cmd)
            def empty(self): return True
        w.agent = type("A", (), {"inbox": _Inbox()})()
    w.jobs.put = lambda job: got.append(job[1])
    lis = Listener(w.on_heard, "gemini", cfg.gemini_key, LIVE, whisper=None, muted=lambda: False,
                   on_speech=w._on_speech)
    threading.Thread(target=lis._loop, daemon=True).start()
    audio = np.concatenate([silence(0.6)] + [x for t, gap in parts for x in (clip(t), silence(gap))] + [silence(0.3)])
    t0 = time.time()
    for i in range(0, len(audio) - BLOCK, BLOCK):  # real time, like a microphone
        lis._q.put(audio[i:i + BLOCK])
        time.sleep(max(0, t0 + (i + BLOCK) / RATE - time.time()))
    end = time.time()
    for _ in range(int(6 / 0.03)):
        lis._q.put(silence(0.03)[:BLOCK]); time.sleep(0.03)
        if len(got) >= max(want_n, 1) and time.time() - end > 2:
            break
    lis._q.put(None)  # end the listening loop
    ok = len(got) == want_n and all(m in " ".join(got).lower() for m in must)
    first = None
    return {"got": got, "error": "" if ok else f"expected {want_n} command(s) with {must}, got {got}"}
