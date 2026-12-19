"""Debug test for Vani's conversation mode, end to end, in the standalone test browser (never your Chrome).

Spoken sentences (Windows test voice) go through the real listener: asleep, Whisper on this PC must
catch "Vani" and nothing else; awake, the live conversation must start jobs through its tools, ignore
room talk, report each finished job, and go to sleep when told.

    .venv\\Scripts\\python.exe tests\\talk_test.py
"""
from __future__ import annotations

import sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np

from vani import app as vapp
from vani.config import load_config, resolve_models
from vani.conversation import Conversation
from vani.listener import Listener, BLOCK, RATE
from tests import standalone


class _Sig:
    def emit(self, *a): pass


class _Bridge:
    def __getattr__(self, name): return _Sig()


def sapi(text: str) -> np.ndarray:
    import os, tempfile, wave, win32com.client
    path = os.path.join(tempfile.gettempdir(), "vani_talk_test.wav")
    fmt = win32com.client.Dispatch("SAPI.SpAudioFormat"); fmt.Type = 18
    st = win32com.client.Dispatch("SAPI.SpFileStream"); st.Format = fmt; st.Open(path, 3)
    v = win32com.client.Dispatch("SAPI.SpVoice"); v.AudioOutputStream = st; v.Speak(text); st.Close()
    with wave.open(path) as wv:
        return np.frombuffer(wv.readframes(wv.getnframes()), np.int16).astype(np.float32) / 32768 * 0.6


cfg = load_config()
resolve_models(cfg)
b = standalone.launch("chrome", fresh=True)
w = vapp.Worker(cfg, _Bridge())
w.browser = b
w.agent = w._new_agent(0)
w.ears.load()
said, tools = [], []
w.talk = Conversation(cfg.gemini_key, cfg.talk_model, cfg.gemini_voice, on_tool=w._tool,
                      on_event=lambda k, t: (said.append(t), print("[vani]", t)) if k == "said" else None)
_tool = w._tool
w._tool = lambda n, a: (tools.append((n, a)), _tool(n, a))[1]
w.talk.on_tool = w._tool
lis = Listener(w.on_heard, "gemini", cfg.gemini_key, cfg.listen_model, whisper=w.ears,
               muted=lambda: w.talk.is_talking(), on_speech=w._on_speech)
lis.wake_local, lis.on_wake = True, w._on_wake
w.listener = lis
threading.Thread(target=lis._loop, daemon=True).start()
threading.Thread(target=lambda: [w._start_task(w.jobs.get()[1]) for _ in iter(int, 1)], daemon=True).start()


def speak(text: str) -> None:
    while w.talk.is_talking():  # don't talk over her (the test has no echo cancellation either)
        time.sleep(0.1)
    print(f"\n>>> {text}")
    audio = np.concatenate([sapi(text), np.zeros(int(RATE * 1.2), np.float32)])
    for i in range(0, len(audio), BLOCK):
        lis._q.put(audio[i:i + BLOCK]); time.sleep(BLOCK / RATE)


def quiet(s: float) -> None:
    end = time.time() + s
    while time.time() < end:
        lis._q.put((np.random.randn(BLOCK) * 0.001).astype(np.float32)); time.sleep(BLOCK / RATE)


def wait_jobs(limit=150) -> None:
    end = time.time() + limit
    quiet(2)
    while (w.tasks or w.talk.is_talking()) and time.time() < end:
        quiet(0.5)
    quiet(4)  # time for her to report


results = []
# 1) asleep: room talk never wakes her, nothing goes to the cloud
speak("Rahul, did you finish your lunch?")
quiet(3)
results.append(("asleep, room talk ignored", not w.talk.is_open, f"open={w.talk.is_open}"))

# 2) wake + a job, in one sentence
speak("Vani, open example dot com and tell me the main heading.")
wait_jobs()
starts = [a for n, a in tools if n == "start_task"]
results.append(("wake word opens the conversation and starts a job", w.talk.is_open and len(starts) == 1,
                f"starts={starts}"))
results.append(("she reports the finished job", any("example" in s.lower() for s in said), f"said={said}"))

# 3) two jobs at once, no wake word needed
n = len(starts); said.clear()
speak("Now open wikipedia and search for Alan Turing, and also open news dot ycombinator dot com and tell me the top story.")
wait_jobs()
starts = [a for n_, a in tools if n_ == "start_task"]
results.append(("two jobs from one sentence", len(starts) - n >= 2, f"new starts={starts[n:]}"))
results.append(("both reported", len(said) >= 2, f"said={said}"))

# 4) room talk while awake: no job, no answer
n_tools = len(tools); said.clear()
speak("Abhishek, have we concluded the meeting with the equity team?")
quiet(6)
results.append(("room talk while awake is ignored", len(tools) == n_tools and not said, f"tools={tools[n_tools:]} said={said}"))

# 5) laughing check over everything she said + sleep
speak("That's all, go to sleep.")
quiet(8)
results.append(("goes to sleep", not w.talk.is_open, f"open={w.talk.is_open}"))

for name, ok, info in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {info[:400]}")
print("\nALL PASSED" if all(r[1] for r in results) else "\nSOME FAILED")
w.talk.close()
standalone.stop("chrome")
