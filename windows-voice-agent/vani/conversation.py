"""Vani's conversation: one live Gemini voice session while she is awake.

You talk, she answers in her own voice straight away. When you ask for something, the model
(the intent agent) calls a tool that hands the job to a background agent and returns at once,
so the conversation never waits for the work. When a job finishes, its result is told to the
conversation and Vani says, in a sentence, that it is done.

Audio is only streamed while you are actually talking (the voice detector on this PC decides),
so silence costs nothing.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import re
import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd

from .listener import LIVE_URL, RATE

OUT_RATE = 24000

SYSTEM = """You are Vani, a voice assistant on the user's Windows PC. The user is Abhishek; he speaks English, \
Hindi and Hinglish. You control his computer and Chrome through background agents.

How to work:
- When he asks for something to be done on the computer or in the browser (open, search, read, write, \
email, sheets, play, compare, collect...), call start_task with a clear English instruction and his exact \
words. One call per separate job; independent jobs run at the same time.
- A correction or follow-up about a running job ("no, the second one", "faster", "also send it") goes to \
update_task for that job. "Stop" goes to stop_task.
- Right after starting a job say only a few words, like "Opening Gmail." Never say a job is done until \
you are told "[task N finished]". When told a job finished, say the result in one short sentence \
("Gmail is open, you have 3 new emails."). If it failed, say so plainly.
- If you are told a task needs permission, ask him the question and call answer_permission with his answer.
- Answer plain questions yourself, briefly.

Style: calm, short, natural. Reply in the language he used. Never laugh, giggle, chuckle, sigh or make \
filler sounds. No small talk, no jokes unless asked.

Silence: the microphone also hears other people in the room, phone and video calls, and other voice \
assistants (for example one called Claude) playing on the speakers. Speak or call a tool only when the \
speech is a request or question for an assistant, or a follow-up to what you just did. Sentences that \
address Abhishek or anyone else by name ("Abhishek, have we...", "Rahul, did you..."), chat between people, \
meetings, and calls are NOT for you: produce no audio at all, not even "I'm here" or "yes". \
When in doubt, stay completely silent. After starting several jobs, speak once, not once per job. \
If he says goodbye, "sleep", "that's all" or "बस", call go_to_sleep.

Words he uses: "Claude" is often heard as "cloud" or "clod": "open cloud", "ask cloud", "cloud code" mean the \
Claude desktop app (or Claude Code inside it). Only "AWS", "cloud console" or "Amazon cloud" mean AWS. \
"Filmora" / "Wondershare" is his video editor; "VS Code" his code editor.

Writing: what you say is also written on his screen under your orb, like captions. So when he asks you to \
write, draft, explain or list something and names no app ("write a tweet about...", "draft a reply", "give me \
three titles"), just answer it yourself: do NOT start a job and do NOT open Notepad or anything else. Start a job \
only when he names where it should go ("in Notepad", "in Gmail", "in Claude").

Eyes: you can see him only when he asks ("look at me", "can you see this", "what am I holding", "what did the \
dice show", "dekho"): call look with his question. It takes one picture and returns a description; \
say it in your own words. Each look is one moment: when he wants you to watch again ("now?", "and this?"), \
call look again. Never look unasked, and never describe the room or people unasked. If the description says a \
secret is visible, never ask for it, repeat it, or pass it to a job."""

TOOLS = [{"functionDeclarations": [
    {"name": "start_task",
     "description": "Start a background job on the user's computer or browser. Returns immediately with a task id.",
     "parameters": {"type": "OBJECT", "properties": {
         "instruction": {"type": "STRING", "description": "What to do, as a clear English instruction"},
         "user_words": {"type": "STRING", "description": "The user's own words that asked for this"}},
         "required": ["instruction", "user_words"]}},
    {"name": "update_task",
     "description": "Give a running job a correction or the next step.",
     "parameters": {"type": "OBJECT", "properties": {
         "task_id": {"type": "INTEGER"}, "instruction": {"type": "STRING"}},
         "required": ["task_id", "instruction"]}},
    {"name": "stop_task",
     "description": "Stop one running job, or all jobs when task_id is left out.",
     "parameters": {"type": "OBJECT", "properties": {"task_id": {"type": "INTEGER"}}}},
    {"name": "list_tasks", "description": "List the jobs running now.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "answer_permission",
     "description": "Pass on the user's yes or no to a job that asked for permission.",
     "parameters": {"type": "OBJECT", "properties": {"allow": {"type": "BOOLEAN"}}, "required": ["allow"]}},
    {"name": "go_to_sleep", "description": "The user is done talking to Vani for now.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "look", "description": "Look through the PC camera once (one picture, read by a vision model) "
     "and get a short description that answers the question.",
     "parameters": {"type": "OBJECT", "properties": {"question": {"type": "STRING"}}, "required": ["question"]}},
]}]


_GREET = r"(?:hey|hi|so|okay|ok|yeah|yes|and|but|arre|acha|achha|listen|sun|suno)"
_NAMED = re.compile(rf"^\W*(?:{_GREET}\W+){{0,3}}([A-Z][a-z]{{2,}}|[\u0900-\u097F]{{2,}})\s*(?:ji|bhai|sir)?\s*[,?!]", re.I)


def addressed_elsewhere(text: str) -> bool:
    """ "Abhishek, have we concluded…", "Rahul, did you…": said to a person, not to Vani."""
    m = _NAMED.match(text or "")
    if not m:
        return False
    from .voice import _is_wake
    name = m.group(1)
    return not _is_wake(name) and name.lower() not in ("vani", "please", "okay", "now", "also", "then", "wait",
                                                         "sorry", "thanks", "no", "yes", "fine", "good", "great")


class _Player:
    """Plays Vani's voice as it streams in. A new reply or an interruption clears what's left."""

    def __init__(self):
        self._buf = np.zeros(0, dtype=np.int16)
        self._lock = threading.Lock()
        self.last_sound = 0.0
        self.level = 0.0
        self._stream = sd.OutputStream(samplerate=OUT_RATE, channels=1, dtype="int16", blocksize=1200,
                                       callback=self._cb)
        self._stream.start()

    def _cb(self, out, frames, t, status):
        with self._lock:
            n = min(frames, len(self._buf))
            out[:n, 0] = self._buf[:n]
            out[n:, 0] = 0
            if n:
                self.level = float(np.abs(self._buf[:n]).mean()) / 6000
                self._buf = self._buf[n:]
                self.last_sound = time.time()

    def add(self, pcm: bytes) -> None:
        with self._lock:
            self._buf = np.concatenate([self._buf, np.frombuffer(pcm, dtype="<i2")])

    def clear(self) -> None:
        with self._lock:
            self._buf = np.zeros(0, dtype=np.int16)

    def talking(self) -> bool:
        with self._lock:
            pending = len(self._buf) > 0
        return pending or time.time() - self.last_sound < 0.5


class Conversation:
    """One Gemini Live voice session. Thread-safe: the listener streams audio in, tasks tell results."""

    def __init__(self, api_key: str, model: str, voice: str, on_tool: Callable[[str, dict], dict],
                 on_event: Callable[[str, str], None] = lambda kind, text: None):
        self.api_key, self.model, self.voice = api_key, model, voice
        self.on_tool, self.on_event = on_tool, on_event
        self.player: _Player | None = None
        self._out: queue.Queue = queue.Queue()   # messages to send (dicts); None closes
        self._notes: list[str] = []              # results to tell once the user stops talking
        self._user_talking = False
        self._ws = None
        self._handle = None                      # session resumption handle, to reconnect seamlessly
        self._alive = False
        self.heard = ""                          # what the user said recently (for the guardrail)
        self.last_activity = time.time()
        self._lock = threading.Lock()

    # ---- lifecycle ----
    def open(self) -> None:
        if self._alive:
            return
        if self.player is None:
            self.player = _Player()
        self._alive = True
        self.last_activity = time.time()
        self.heard = ""
        self._out = queue.Queue()
        self._gen = getattr(self, "_gen", 0) + 1
        threading.Thread(target=self._run, args=(self._gen,), daemon=True, name="vani-conversation").start()

    def close(self) -> None:
        self._alive = False
        self._out.put(None)
        if self.player:
            self.player.clear()

    @property
    def is_open(self) -> bool:
        return self._alive

    def is_talking(self) -> bool:
        return bool(self.player and self.player.talking())

    # ---- input ----
    def speech_start(self) -> None:
        self._user_talking = True
        if self.player:
            self.player.clear()  # he started talking: Vani stops

    def send_audio(self, pcm16: bytes) -> None:
        self._out.put({"realtimeInput": {"audio": {"data": base64.b64encode(pcm16).decode(),
                                                     "mimeType": f"audio/pcm;rate={RATE}"}}})

    def speech_end(self) -> None:
        self._out.put({"realtimeInput": {"audioStreamEnd": True}})
        self._user_talking = False
        threading.Timer(0.8, self._flush_notes).start()

    def tell(self, text: str) -> None:
        """Tell the conversation something (a task finished, a question): Vani speaks about it."""
        with self._lock:
            self._notes.append(text)
        if not self._user_talking:
            self._flush_notes()

    def _flush_notes(self) -> None:
        if self._user_talking:
            return
        with self._lock:
            notes, self._notes = self._notes, []
        if notes:
            self._out.put({"clientContent": {"turns": [{"role": "user", "parts": [{"text": "\n".join(notes)}]}],
                                             "turnComplete": True}})

    # ---- the session ----
    def _setup(self) -> dict:
        s = {"model": f"models/{self.model}",
             "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                 "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}},
             "systemInstruction": {"parts": [{"text": SYSTEM}]},
             "tools": TOOLS,
             "proactivity": {"proactiveAudio": True},  # the model may ignore speech that isn't for it
             "inputAudioTranscription": {}, "outputAudioTranscription": {},
             "realtimeInputConfig": {"automaticActivityDetection": {"silenceDurationMs": 600}},
             # Live bills the WHOLE remembered conversation on every turn, so keep it short: once it passes
             # ~24k tokens the oldest part (old camera pictures first of all) is dropped down to ~10k.
             "contextWindowCompression": {
                 "triggerTokens": int(os.environ.get("VANI_LIVE_MAX_TOKENS", "24000")),
                 "slidingWindow": {"targetTokens": int(os.environ.get("VANI_LIVE_KEEP_TOKENS", "10000"))}},
             "sessionResumption": {"handle": self._handle} if self._handle else {}}
        return {"setup": s}

    def _live(self, gen: int) -> bool:
        return self._alive and getattr(self, "_gen", 0) == gen

    def _run(self, gen: int) -> None:
        from websockets.sync.client import connect
        fails = 0
        q = self._out  # this conversation's outbox (a later open() gets a new one)
        while self._live(gen):
            try:
                with connect(LIVE_URL, additional_headers={"x-goog-api-key": self.api_key},
                             open_timeout=10, close_timeout=1, max_size=None) as ws:
                    ws.send(json.dumps(self._setup()))
                    ws.recv(timeout=10)  # setupComplete
                    print(f"[talk] connected ({self.model})")
                    fails = 0
                    self._ws = ws
                    sender = threading.Thread(target=self._send_loop, args=(ws, q), daemon=True)
                    sender.start()
                    self._recv_loop(ws, gen)
            except Exception as e:
                if not self._live(gen):
                    break
                fails += 1
                print(f"[talk] connection: {type(e).__name__}: {str(e)[:150]}")
                if fails >= 2:
                    self._handle = None  # a stale resumption handle: start fresh
                time.sleep(min(5, fails))
            finally:
                self._ws = None
        print("[talk] closed")

    def _send_loop(self, ws, q) -> None:
        while True:
            msg = q.get()
            if msg is None:
                try:
                    ws.close()
                except Exception:
                    pass
                return
            try:
                ws.send(json.dumps(msg))
            except Exception:
                q.put(msg)  # keep it for the reconnected session
                return

    def _recv_loop(self, ws, gen: int) -> None:
        said, turn_in, usage = "", "", None
        self._acted = False
        while self._live(gen):
            try:
                msg = json.loads(ws.recv(timeout=60))
            except TimeoutError:
                continue
            if "sessionResumptionUpdate" in msg:
                h = msg["sessionResumptionUpdate"].get("newHandle")
                if h:
                    self._handle = h
            if "goAway" in msg:
                print("[talk] server asked to reconnect")
                self._out.put(None)
                return
            if msg.get("usageMetadata"):
                usage = msg["usageMetadata"]  # the latest count for this turn; recorded when the turn completes
            if "toolCall" in msg:
                self._acted = True  # a real request: its reply is never gated
                self._tools(msg["toolCall"].get("functionCalls", []))
            sc = msg.get("serverContent") or {}
            if not sc:
                continue
            heard = (sc.get("inputTranscription") or {}).get("text", "")
            if heard:
                self.heard = (self.heard + heard)[-600:]
                turn_in += heard
                self.on_event("heard", heard)
            gated = not self._acted and addressed_elsewhere(turn_in)
            for part in (sc.get("modelTurn") or {}).get("parts", []):
                data = (part.get("inlineData") or {}).get("data")
                if data and self.player and not gated:
                    self.player.add(base64.b64decode(data))
                    self.last_activity = time.time()
            said += (sc.get("outputTranscription") or {}).get("text", "")
            if sc.get("interrupted") and self.player:
                self.player.clear()
            if sc.get("turnComplete"):
                if usage:
                    try:
                        from . import usage as cost
                        c = cost.live_turn(self.model, usage, turn_in.strip(), said.strip())
                        print(f"[cost] voice turn ${c:.5f} ({usage.get('promptTokenCount', 0)} in / "
                              f"{usage.get('responseTokenCount', 0)} out tokens)")
                        action, why = cost.check_turn(usage, c)
                        if why:
                            print(f"[budget] {action}: {why}")
                        if action == "stop":
                            self.on_event("budget", why)  # the app closes the conversation
                        elif action == "reset":
                            self.on_event("budget_reset", why)
                            self._handle = None   # reconnect with NO memory: the piled-up context is gone
                            self._out.put(None)   # closes this socket; _run reconnects fresh
                            return
                    except Exception as e:
                        print(f"[cost] {e}")
                    usage = None
                if said.strip():
                    if gated:
                        print(f"[talk] kept quiet (said to someone else: {turn_in.strip()[:80]!r})")
                    else:
                        self.on_event("said", said.strip())
                said, turn_in, self._acted = "", "", False

    def _tools(self, calls: list[dict]) -> None:
        responses = []
        for fc in calls:
            name, args = fc.get("name", ""), fc.get("args") or {}
            if name == "look":  # a few seconds (camera + GPT-6.3 Astra): answered from its own thread
                threading.Thread(target=self._look, args=(fc.get("id"), str(args.get("question", ""))),
                                 daemon=True, name="look").start()
                continue
            try:
                result = self.on_tool(name, args)
            except Exception as e:
                result = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            self.last_activity = time.time()
            responses.append({"id": fc.get("id"), "name": name, "response": result})
        if responses:
            self._out.put({"toolResponse": {"functionResponses": responses}})

    def _look(self, call_id, question: str) -> None:
        """Camera pictures go to GPT-6.3 Astra (vani/eyes.py); only its words come back here, never a picture."""
        try:
            from . import eyes
            seen = eyes.look(question)
        except Exception as e:
            seen = f"The camera look failed: {type(e).__name__}: {str(e)[:150]}"
        self.on_event("camera", f"looked ({question[:60]}): {seen[:160]}")
        self.last_activity = time.time()
        self._out.put({"toolResponse": {"functionResponses": [
            {"id": call_id, "name": "look", "response": {"result": seen}}]}})
