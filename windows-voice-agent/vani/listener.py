"""Always-on listening with Gemini Live.

One microphone stream stays open. A light voice detector on this PC cuts what you say into
utterances. Each utterance is streamed to Gemini Live (a live transcription model) *while you
talk*, so the text is ready about half a second after you stop, in whatever language you
spoke. Silence and background noise never leave the PC. If Gemini can't be reached, Whisper
on this PC transcribes instead.
"""
from __future__ import annotations

import base64
import json
import queue
import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd

RATE = 16000
BLOCK = 480  # 30 ms
LIVE_URL = ("wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")


def pick_live_model(api_key: str) -> str:
    """Newest Gemini live transcription model this key can use."""
    import requests
    try:
        models = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                              params={"key": api_key, "pageSize": 1000}, timeout=15).json().get("models", [])
        live = [m["name"].split("/", 1)[1] for m in models
                if "bidiGenerateContent" in m.get("supportedGenerationMethods", [])]
    except Exception:
        live = []
    for pref in ("gemini-transcribe-live-1",):
        if pref in live:
            return pref
    trans = sorted((n for n in live if "transcribe" in n), reverse=True)
    return trans[0] if trans else "gemini-transcribe-live-1"


class _LiveSession:
    """One utterance streamed to Gemini Live. Audio sent before the connection is ready is buffered."""

    def __init__(self, api_key: str, model: str):
        self.api_key, self.model = api_key, model
        self.audio: queue.Queue = queue.Queue()
        self.text = ""
        self.error: str | None = None
        self.done = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="vani-live").start()

    def send(self, pcm16: bytes) -> None:
        self.audio.put(pcm16)

    def finish(self) -> None:
        self.audio.put(None)

    def cancel(self) -> None:
        self.audio.put(False)

    def _run(self) -> None:
        from websockets.sync.client import connect
        try:
            with connect(LIVE_URL, additional_headers={"x-goog-api-key": self.api_key},
                         open_timeout=8, close_timeout=1) as ws:
                ws.send(json.dumps({"setup": {"model": f"models/{self.model}", "inputAudioTranscription": {}}}))
                ws.recv(timeout=8)  # setupComplete
                while True:
                    chunk = self.audio.get()
                    if chunk is False:
                        return
                    if chunk is None:
                        break
                    ws.send(json.dumps({"realtimeInput": {"audio": {
                        "data": base64.b64encode(chunk).decode(), "mimeType": f"audio/pcm;rate={RATE}"}}}))
                ws.send(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
                deadline = time.time() + 6
                while time.time() < deadline:
                    try:
                        msg = json.loads(ws.recv(timeout=1.2 if self.text else 1.5))
                    except TimeoutError:
                        break
                    sc = msg.get("serverContent") or {}
                    if "inputTranscription" in sc:
                        self.text += sc["inputTranscription"].get("text", "")
                    if self.text and (sc.get("turnComplete") or sc.get("generationComplete")):
                        break
        except Exception as e:
            self.error = f"{type(e).__name__}: {str(e)[:120]}"
        finally:
            self.text = self.text.strip()
            self.done.set()


class Listener(threading.Thread):
    """Hears every utterance and passes its text to on_text(text)."""

    def __init__(self, on_text: Callable[[str], None], engine: str, api_key: str, model: str,
                 whisper=None, muted: Callable[[], bool] = lambda: False,
                 on_speech: Callable[[bool], None] = lambda talking: None, end_silence: float = 0.7):
        super().__init__(daemon=True, name="vani-listener")
        self.on_text, self.engine, self.api_key, self.model = on_text, engine, api_key, model
        self.whisper, self.muted, self.on_speech, self.end_silence = whisper, muted, on_speech, end_silence
        self._q: queue.Queue = queue.Queue()
        self.cloud = None  # CloudEars: Gemini transcribes a recording Live returned nothing for
        self.on_level: Callable[[float], None] = lambda v: None  # voice level while talking, for the orb
        # Conversation mode: asleep, only Whisper on this PC listens (for "Vani"; nothing leaves the PC);
        # awake, speech is streamed straight into the live conversation (self.stream).
        self.wake_local = False
        self.stream = None
        self.on_wake: Callable[[str, np.ndarray], None] = lambda text, audio: None

    def _cb(self, indata, frames, t, status) -> None:
        self._q.put(indata[:, 0].copy())

    def run(self) -> None:
        while True:
            try:
                with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=self._cb):
                    self._watchdog = True  # a real microphone: it must keep sending audio
                    self._loop()
            except Exception as e:
                print(f"[listen] microphone error: {e}; retrying")
                time.sleep(2)

    def _loop(self) -> None:
        block_s = BLOCK / RATE
        floor = 0.004               # background noise level, learnt as we go
        pre: list[np.ndarray] = []  # audio just before speech starts
        talking, loud_run, silent_for = False, 0, 0.0
        utter: list[np.ndarray] = []
        session: _LiveSession | None = None
        stream = None  # the conversation this sentence is streamed into
        last_alive = time.time()
        while True:
            try:
                block = self._q.get(timeout=3 if getattr(self, "_watchdog", False) else None)
            except queue.Empty:
                # Windows stopped sending microphone audio (headset plugged in or out, device asleep,
                # another app took it) without any error: reopen the microphone instead of going deaf
                raise RuntimeError("the microphone stopped sending audio")
            if block is None:  # asked to stop (tests)
                return
            if time.time() - last_alive > 600:
                last_alive = time.time()
                print(f"[listen] alive {time.strftime('%H:%M:%S')}")
            if self.muted():  # Vani is speaking: don't transcribe her own voice
                if talking and session:
                    session.cancel()
                if talking and stream is not None:
                    stream.speech_end()
                talking, session, stream, utter, pre, loud_run = False, None, None, [], [], 0
                continue
            rms = float(np.sqrt(np.mean(block ** 2)))
            threshold = max(floor * 3.2, 0.007)
            loud = rms > threshold
            if not talking:
                floor = floor * 0.97 + min(rms, 0.05) * 0.03 if not loud else floor
                pre = (pre + [block])[-17:]  # ~0.5 s
                loud_run = loud_run + 1 if loud else 0
                if loud_run >= 2:  # 60 ms of sound: someone started talking
                    talking, silent_for, utter = True, 0.0, list(pre)
                    self.on_speech(True)
                    stream = self.stream
                    if stream is not None:  # awake: straight into the conversation
                        stream.speech_start()
                        stream.send_audio(_pcm16(np.concatenate(utter)))
                    elif self.wake_local:
                        pass  # asleep: Whisper on this PC checks for "Vani" when the sentence ends
                    elif self.engine == "gemini" and self.api_key:
                        session = _LiveSession(self.api_key, self.model)
                        session.send(_pcm16(np.concatenate(utter)))
                continue
            utter.append(block)
            self.on_level(min(1.0, rms / (threshold * 4)))
            if session:
                session.send(_pcm16(block))
            if stream is not None:
                stream.send_audio(_pcm16(block))
            silent_for = 0.0 if loud else silent_for + block_s
            too_long = len(utter) * block_s > 30
            if silent_for >= self.end_silence or too_long:
                talking = False
                self.on_speech(False)
                audio = np.concatenate(utter)
                speech_s = len(utter) * block_s - silent_for - len(pre) * block_s
                if stream is not None:
                    stream.speech_end()
                    stream = None
                elif self.wake_local:
                    if speech_s >= 0.25:
                        threading.Thread(target=self._wake_check, args=(audio,), daemon=True).start()
                elif speech_s < 0.25:  # a click or a bump, not speech
                    if session:
                        session.cancel()
                else:
                    if session:
                        session.finish()
                    threading.Thread(target=self._finish, args=(session, audio), daemon=True).start()
                session, utter, pre, loud_run = None, [], [], 0

    def _wake_check(self, audio: np.ndarray) -> None:
        """Asleep: Whisper on this PC listens for "Vani". Nothing is sent anywhere, nothing is logged
        unless she was called (what people say in the room stays private)."""
        if self.whisper is None or len(audio) / RATE > 20:
            return
        try:
            text = self.whisper.transcribe(audio)
        except Exception as e:
            print(f"[listen] wake check failed: {e}")
            return
        from .voice import split_wake
        if text and split_wake(text)[0]:
            print(f"[listen] local: {text!r}")
            self.on_wake(text, audio)

    def _finish(self, session: _LiveSession | None, audio: np.ndarray) -> None:
        t0 = time.time()
        text = ""
        if session:
            session.done.wait(9)
            text = session.text
            if session.error:
                print(f"[listen] Gemini Live: {session.error}")
            else:
                print(f"[listen] live {time.time() - t0:.2f}s: {text!r}")
        # Live came back empty for real speech (not a bump): Gemini transcribes the whole recording.
        # Whisper on this PC is only used when Gemini can't be reached, because on quiet or short
        # speech it makes up words ("Thank you.") that Vani would then act on.
        real_speech = len(audio) / RATE > 1.3 and _stands_out(audio)  # some talk, louder than the room
        if not text and (session is None or session.error or real_speech):
            cloud_failed = self.cloud is None
            if self.cloud is not None:
                t1 = time.time()
                try:
                    text = self.cloud.transcribe(audio)
                    print(f"[listen] gemini {time.time() - t1:.2f}s: {text!r}")
                except Exception as e:
                    cloud_failed = True
                    print(f"[listen] gemini failed: {type(e).__name__}: {str(e)[:120]}")
            if cloud_failed and self.whisper is not None:
                try:
                    text = self.whisper.transcribe(audio)
                    print(f"[listen] whisper: {text!r}")
                    if _HALLUCINATION.fullmatch(text.strip().lower()):
                        text = ""
                except Exception as e:
                    print(f"[listen] whisper failed: {e}")
        if text.strip():
            from .vocab import fix_names
            self.on_text(fix_names(text.strip()))


import re  # noqa: E402

# what Whisper commonly invents from silence or noise
_HALLUCINATION = re.compile(r"(thank you|thanks|thanks for watching|you|bye|okay|yeah|hello)[.!?]*")


def _stands_out(audio: np.ndarray) -> bool:
    """Voice rises well above the room's own level for at least ~0.2 s (not a hum or steady noise)."""
    n = len(audio) // BLOCK
    if n < 8:
        return False
    rms = np.sqrt(np.mean(audio[:n * BLOCK].reshape(n, BLOCK) ** 2, axis=1))
    room = max(float(np.percentile(rms, 20)), 1e-4)
    return int(np.sum(rms > room * 4)) >= 7


class CloudEars:
    """Whole-recording transcription with a normal Gemini call, for when Live returns nothing."""

    PROMPT = ("Transcribe exactly the words spoken in this short microphone recording, in the language "
              "and script they were spoken in (Hindi in Devanagari, English in Latin letters, mixed speech "
              "as spoken). Do not add or guess words. Laughter, coughs, music or noise are not speech. "
              "If there are no clearly spoken words, output nothing.")

    def __init__(self, api_key: str, model: str):
        from .gemini import GeminiEars
        self._ears = GeminiEars(api_key, model, timeout=8)
        self._ears.PROMPT = self.PROMPT

    def transcribe(self, audio: np.ndarray) -> str:
        text = self._ears.transcribe(audio).strip()
        t = text.strip(" .\"'").lower()
        if t in ("", "nothing", "no speech", "(no speech)") or _JUNK.fullmatch(t):
            return ""
        return text


# what a transcriber writes for noise: timestamps, bare numbers, <noise>, [music]
_JUNK = re.compile(r"[\d\s:.,\-–to]*|<[^>]*>|\[[^\]]*\]|\([^)]*\)|(?:hmm+|hnn+|mm+|uh+|um+|ah+|la)[\s.!]*(?:hmm+|hnn+|mm+|uh+|um+|ah+|la)*[\s.!]*")


def _pcm16(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
