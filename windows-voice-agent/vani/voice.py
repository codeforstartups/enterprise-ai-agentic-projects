"""Whisper on this PC (fallback / offline listening), the "Hey Vani" words, and Vani's voice out."""
from __future__ import annotations

import os
import queue
import re
import sysconfig
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
BLOCK = 480  # 30 ms


def _add_cuda_dll_dirs() -> None:
    """Let ctranslate2 find the cuBLAS/cuDNN DLLs installed by the nvidia-* pip packages."""
    base = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
    if not base.exists():
        return
    for bin_dir in base.glob("*/bin"):
        os.add_dll_directory(str(bin_dir))
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


class Ears:
    """Records one utterance and turns it into text."""

    def __init__(self, model_size: str = "small", device: str = "auto", language: str | None = "en"):
        self.model_size = model_size
        self.device = device
        self.language = language
        self._model = None
        self.device_used = ""
        self._lock = threading.Lock()  # the wake-word listener and commands share one model
        self.cloud = None  # GeminiEars: used for commands (any language); Whisper stays for the wake word

    def load(self) -> None:
        if self._model is not None:
            return
        _add_cuda_dll_dirs()
        from faster_whisper import WhisperModel

        attempts = [("cuda", "float16"), ("cpu", "int8")] if self.device in ("auto", "cuda") else [("cpu", "int8")]
        last_err = None
        for dev, compute in attempts:
            try:
                model = WhisperModel(self.model_size, device=dev, compute_type=compute)
                # Warm up: CUDA problems often only show at the first transcription.
                list(model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), beam_size=1)[0])
                self._model, self.device_used = model, dev
                return
            except Exception as e:  # fall back to CPU
                last_err = e
        raise RuntimeError(f"Could not load the speech model: {last_err}")

    def record(self, max_seconds: float = 15, silence_seconds: float = 1.2, start_timeout: float = 6) -> np.ndarray | None:
        """Record until the speaker pauses. Returns None if nobody spoke."""
        q: queue.Queue = queue.Queue()

        def cb(indata, frames, t, status):
            q.put(indata[:, 0].copy())

        chunks, started, silent_for, elapsed = [], False, 0.0, 0.0
        noise = []
        block_s = BLOCK / SAMPLE_RATE
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=cb):
            while elapsed < max_seconds:
                block = q.get()
                elapsed += block_s
                rms = float(np.sqrt(np.mean(block**2)))
                if len(noise) < 10:  # first 0.3 s: measure background noise
                    noise.append(rms)
                    continue
                threshold = max(np.median(noise) * 3.0, 0.008)
                loud = rms > threshold
                if not started:
                    chunks = (chunks + [block])[-10:]  # keep a little audio before speech starts
                    if loud:
                        started = True
                    elif elapsed > start_timeout:
                        return None
                    continue
                chunks.append(block)
                silent_for = 0.0 if loud else silent_for + block_s
                if silent_for >= silence_seconds:
                    break
        return np.concatenate(chunks) if started else None

    def transcribe(self, audio: np.ndarray) -> str:
        self.load()
        with self._lock:
            segments, _ = self._model.transcribe(audio, language=self.language, beam_size=1, vad_filter=True,
                                                 hotwords="Vani")
            return " ".join(s.text.strip() for s in segments).strip()

    def transcribe_command(self, audio: np.ndarray) -> str:
        """Gemini for the command when available (any language); local Whisper if it fails or is off."""
        if self.cloud is not None:
            try:
                text = self.cloud.transcribe(audio)
                print(f"[listen] gemini: {text!r}")
                return text
            except Exception as e:
                print(f"[listen] Gemini listening failed, using Whisper: {str(e)[:100]}")
        return self.transcribe(audio)

    def listen(self, **kw) -> str:
        audio = self.record(**kw)
        return self.transcribe_command(audio) if audio is not None else ""


_YES = re.compile(r"\b(yes|yeah|yep|yup|sure|confirm|confirmed|go ahead|do it|ok|okay|haan|han|ha)\b", re.I)
_NO = re.compile(r"\b(no|nope|don't|do not|cancel|stop|wait|nahi|mat)\b", re.I)


# "Hey Vani" as Whisper may spell it (also in Hindi script), at the start of what was said
WAKE = re.compile(
    r"^\W*(?:(?:hey|hi|hay|he|a|ok|okay|hello|suno|arre|are|हे|हाय|अरे|सुनो|ओके|हेलो|हैलो)[\s,.!।]+)?"
    r"(?:vani|vaani|vanni|vaany|vanee|wani|waani|wanee|bani|baani|vani's|hevani|heyvani|havani|hivani"
    r"|वाणी|वानी|वाड़ी|वाणि|वानि|बानी)(?![\w\u0900-\u097F])[\s,.!?:।]*",
    re.I)
STOP = re.compile(r"\b(stop|cancel|ruko|ruk jao|bas|band karo)\b|रुको|रुक जाओ|बस करो|बंद करो", re.I)


# How "Vani" / "Hey Vani" actually comes out of speech-to-text
_WAKE_WORDS = {"barney", "barny", "varny", "varnie", "dewani", "diwani", "deewani", "vaani's", "wanee", "vahni", "vonnie", "bawni", "fani", 
    "vani", "vaani", "vanni", "vaany", "vanee", "vany", "vanie", "vaanee", "wani", "waani", "wanee", "wanni",
    "bani", "baani", "varni", "varney", "varny", "vaney", "vanny", "vonny", "vonnie", "bonnie", "bonny", "fani",
    "evani", "ivani", "avani", "hevani", "heyvani", "havani", "hivani", "hayvani", "shivani", "devani",
    "वाणी", "वानी", "वाड़ी", "वाणि", "वानि", "बानी", "वाणीं", "वनी", "वाने", "वानें", "वाणे", "वनि",
    "vonne", "vonic", "vanny", "vaane",
}
_GREET = {"hey", "hi", "hay", "he", "a", "ok", "okay", "hello", "suno", "arre", "are", "so", "oh", "o", "yo",
          "acha", "achha", "हे", "हाय", "अरे", "सुनो", "ओके", "हेलो", "हैलो", "ए"}
_TOKEN = re.compile(r"[\w\u0900-\u097F']+")


def _is_wake(word: str) -> bool:
    w = word.lower().strip("'")
    if w in _WAKE_WORDS or w.endswith("'s") and w[:-2] in _WAKE_WORDS:
        return True
    if not w.isascii():  # Hindi script: "हेवाने" is "Hey Vani" written as one word
        for hey in ("हे", "है", "हाय", "ए"):
            if w.startswith(hey) and len(w) > len(hey) and w[len(hey):] in _WAKE_WORDS:
                return True
        return False
    if len(w) < 3:
        return False
    import difflib
    return max(difflib.SequenceMatcher(None, w, t).ratio() for t in ("vani", "vaani", "heyvani")) >= 0.8


def _near_wake(word: str) -> bool:
    """Right after "hey"/"hi", a near miss of "Vani" ("Vonne", "Vane", "Waney") counts too."""
    w = word.lower()
    if not w.isascii() or len(w) < 3 or w[0] not in "vwb":
        return False
    import difflib
    return difflib.SequenceMatcher(None, w, "vani").ratio() >= 0.6


def split_wake(text: str) -> tuple[bool, str]:
    """Vani may be called at the start of any sentence: "Okay, here goes. Hey Vani, open YouTube."
    A mention in the middle of a sentence ("…I told Vani…") does not count."""
    called, command = _split_wake_start(text)
    if called:
        return called, command
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    for i in range(1, len(parts)):
        called, command = _split_wake_start(" ".join(parts[i:]))
        if called:
            return called, command
    return False, text


def _split_wake_start(text: str) -> tuple[bool, str]:
    """(was Vani called, the command after the wake word).

    The wake word may follow a greeting ("hey", "ok", "हे"…) and must be among the first words.
    """
    text = text or ""
    tokens = list(_TOKEN.finditer(text))[:4]
    for i, m in enumerate(tokens):
        word = m.group(0)
        nxt = tokens[i + 1].group(0) if i + 1 < len(tokens) else ""
        # Live often writes a lone "Vani" as "Vanne" / "Vane": a near miss said on its own, or
        # followed by a comma, at the very start counts too
        alone = i == 0 and _near_wake(word) and (len(tokens) == 1 or text[m.end():].lstrip().startswith(","))
        if _is_wake(word) or alone or (nxt and word.lower() in _GREET and (_is_wake(word + nxt) or _near_wake(nxt))):
            end = m.end() if (_is_wake(word) or alone) else tokens[i + 1].end()
            return True, text[end:].strip(" ,.!?:;-।")
        if word.lower() not in _GREET:
            return False, ""
    return False, ""


def is_no(text: str) -> bool:
    return bool(_NO.search(text))


def is_yes(text: str) -> bool:
    return bool(_YES.search(text)) and not _NO.search(text)




class Mouth:
    """Speaks replies on its own thread.

    engine: "off" (silent: replies are shown as text), "gemini" (Gemini's natural
    voices) or "windows" (built-in offline voice). There is no silent switch from
    Gemini to the Windows voice: if Gemini can't speak, on_error is called and the
    reply stays on screen as text.
    """

    def __init__(self, rate: int = 1, engine: str = "off", gemini_voice=None, on_error=None):
        self.rate = rate
        self.engine = engine
        self.gemini = gemini_voice
        self.on_error = on_error or (lambda msg: None)
        self._q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self.speaking = threading.Event()  # the listener ignores the mic while Vani talks
        self.quiet_since = 0.0
        threading.Thread(target=self._run, daemon=True, name="vani-tts").start()

    def is_talking(self) -> bool:
        return self.speaking.is_set() or time.time() - self.quiet_since < 0.4

    _cache: dict = {}

    def prepare(self, phrases: list[str]) -> None:
        """Make short replies ahead of time so they play instantly ("On it")."""
        for t in phrases:
            try:
                if self.gemini and t not in self._cache:
                    self._cache[t] = self.gemini.synth(t)
            except Exception as e:
                print(f"[voice] could not prepare {t!r}: {str(e)[:80]}")

    def _speak_gemini(self, text: str) -> bool:
        from .gemini import TTS_RATE
        try:
            audio = self._cache.get(text)
            if audio is None:
                audio = self.gemini.synth(text)
        except Exception as e:
            print(f"[voice] Gemini voice failed: {str(e)[:160]}")
            self.on_error(f"Gemini voice failed: {str(e)[:100]}")
            return False
        if self._stop.is_set():
            return True
        import numpy as np
        audio = np.array(audio, dtype=np.float32)  # a copy: never change the cached clip
        if audio.dtype != np.float32 or (audio.size and np.abs(audio).max() > 1.5):
            audio = audio / 32768.0
        fade = min(len(audio) // 4, int(TTS_RATE * 0.03))
        if fade > 0:  # fade in/out: no click or crackle when speech starts and stops
            ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
            audio[:fade] *= ramp
            audio[-fade:] *= ramp[::-1]
        audio = np.concatenate([audio, np.zeros(int(TTS_RATE * 0.15), dtype=np.float32)])
        try:
            sd.play(audio, TTS_RATE)
        except Exception as e:
            print(f"[voice] could not play: {e}")
            return False
        end = time.time() + len(audio) / TTS_RATE + 0.3
        while time.time() < end:
            if self._stop.is_set():
                sd.stop()
                break
            time.sleep(0.05)
        return True

    def _run(self) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        voice.Rate = self.rate
        while True:
            text, done = self._q.get()
            self._stop.clear()
            try:
                if self.engine == "off":
                    continue
                self.speaking.set()
                if self.engine == "gemini":
                    if self.gemini:
                        self._speak_gemini(text)
                    continue
                voice.Speak(text, 1)  # 1 = asynchronous, so we can interrupt
                while not voice.WaitUntilDone(100):
                    if self._stop.is_set():
                        voice.Speak("", 3)  # purge
                        break
            except Exception:
                pass
            finally:
                if self.speaking.is_set():
                    self.speaking.clear()
                    self.quiet_since = time.time()
                done.set()

    def say(self, text: str, block: bool = False) -> None:
        if not text:
            return
        done = threading.Event()
        self._q.put((text, done))
        if block:
            done.wait()

    def stop(self) -> None:
        while not self._q.empty():
            try:
                _, done = self._q.get_nowait()
                done.set()
            except queue.Empty:
                break
        self._stop.set()
        time.sleep(0.15)
