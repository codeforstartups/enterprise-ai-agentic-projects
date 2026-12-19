"""Debug test for Vani's listening: plays spoken sentences, with real pauses, through the same
microphone pipeline (voice detector -> Gemini Live -> wake word -> sentence collector) and checks
which commands Vani would run. Chrome and the AI agent are not touched.

    .venv\\Scripts\\python.exe tests\\listen_selftest.py
"""
import sys, time, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from scipy.signal import resample_poly
from vani.config import load_config
from vani.gemini import GeminiVoice
from vani.listener import Listener, BLOCK, RATE, pick_live_model
from vani import app as vapp


class _Sig:
    def __init__(self, name): self.name = name
    def emit(self, *a): pass


class _Bridge:
    def __getattr__(self, name): return _Sig(name)


cfg = load_config()
vapp.resolve_models(cfg)
voice = GeminiVoice(cfg.gemini_key, cfg.gemini_tts_model, "Puck", "")


def _sapi(text: str) -> np.ndarray:
    """Test speech from the Windows voice, used when Gemini's voice is rate-limited."""
    import os, tempfile, wave, win32com.client
    path = os.path.join(tempfile.gettempdir(), "vani_selftest.wav")
    fmt = win32com.client.Dispatch("SAPI.SpAudioFormat"); fmt.Type = 18  # 16 kHz 16-bit mono
    stream = win32com.client.Dispatch("SAPI.SpFileStream"); stream.Format = fmt
    stream.Open(path, 3)
    v = win32com.client.Dispatch("SAPI.SpVoice"); v.AudioOutputStream = stream; v.Speak(text); stream.Close()
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def say(text: str) -> np.ndarray:
    for _ in range(2):
        try:
            pcm = voice.synth(text)
            return resample_poly(pcm.astype(np.float32) / 32768, 2, 3).astype(np.float32)  # 24k -> 16k
        except Exception:
            time.sleep(1)
    return _sapi(text)


def silence(s: float) -> np.ndarray:
    return (np.random.randn(int(RATE * s)) * 0.0015).astype(np.float32)  # quiet room noise


CASES = [
    ("pieces with pauses (your real case)",
     [("Hey Vani, can you open", 1.0), ("GitHub and open", 0.9), ("the project repository enterprise AI agent", 0)],
     1, ["github", "enterprise"]),
    ("one sentence", [("Hey Vani, scroll down please.", 0)], 1, ["scroll"]),
    ("two separate commands, long gap", [("Hey Vani, open GitHub.", 4.0), ("Hey Vani, scroll down.", 0)], 2, ["github"]),
    ("background talk, no wake word", [("Can you open the project repository please.", 0)], 0, []),
    ("Hindi", [("Hey Vani, mera Gmail kholo", 0.8), ("aur naye email dikhao", 0)], 1, []),
    ("follow-up after a task, no wake word", [("Select the first four emails and delete them.", 0)], 1, ["delete"], "after_task"),
    ("Hey Vani while busy goes into the task", [("Hey Vani, open Claude Academy.", 0)], 1, ["claude"], "busy"),
    ("command while busy, no wake word", [("Can you open Gmail?", 0)], 1, ["gmail"], "busy"),
    ("short step while busy, no wake word", [("Go to roadmap.", 0)], 1, ["roadmap"], "busy"),
    ("room chat while busy is ignored", [("Yeah so Abhishek, have we concluded the meeting with the equity team?", 0)], 0, [], "busy"),
]

ok_all = True
live_model = pick_live_model(cfg.gemini_key) if cfg.listen_model == "auto" else cfg.listen_model
for name, parts, want_n, must, *mode in CASES:
    got: list[str] = []
    w = vapp.Worker(cfg, _Bridge())
    if "after_task" in mode:
        w.follow_until = time.time() + 60
    if "busy" in mode:
        w.busy.set()
        w.request_stop = lambda: got.append("STOPPED")

        class _Inbox:  # stands in for the running task
            def put(self, cmd): got.append(cmd)
            def empty(self): return True
        w.agent = type("A", (), {"inbox": _Inbox()})()
        w.mouth = type("M", (), {"_cache": {}, "say": lambda *a, **k: None, "is_talking": lambda *a: False})()
    w.jobs.put = lambda job: got.append(job[1])
    lis = Listener(w.on_heard, "gemini", cfg.gemini_key, live_model, whisper=None,
                   muted=lambda: False, on_speech=w._on_speech)
    threading.Thread(target=lis._loop, daemon=True).start()
    audio = np.concatenate([silence(0.6)] + [x for t, gap in parts for x in (say(t), silence(gap))] + [silence(0.3)])
    t0 = time.time()
    for i in range(0, len(audio) - BLOCK, BLOCK):  # real time, like a microphone
        lis._q.put(audio[i:i + BLOCK])
        time.sleep(max(0, t0 + (i + BLOCK) / RATE - time.time()))
    end = time.time()
    lis._q.put(silence(0.03))
    for _ in range(int(6 / 0.03)):
        lis._q.put(silence(0.03)[:BLOCK]); time.sleep(0.03)
        if len(got) >= max(want_n, 1) and time.time() - end > 2: break
    delay = time.time() - end
    ok = len(got) == want_n and all(m in " ".join(got).lower() for m in must)
    ok_all &= ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {len(got)} command(s) {got}")
print("\nALL PASSED" if ok_all else "\nSOME FAILED")
